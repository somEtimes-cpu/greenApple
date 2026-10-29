"""ID-only, best-effort delivery; shadow failures never enter evidence retry policy."""

import asyncio
import logging
from uuid import UUID

from rq.exceptions import DuplicateJobError

from app.auth.ledger import LedgerAccess
from app.decision_shadow.client import DecisionClient, DecisionSettings
from app.decision_shadow.service import evaluate_shadow
from app.jobs.queue import evidence_queue, redis_connection
from app.provisioning.settings import ProvisioningSettings, make_engine

logger = logging.getLogger(__name__)


def enqueue_shadow(*, access: LedgerAccess, proposal_id: UUID) -> None:
    """Only call after commit; no configuration/queue error may escape this boundary."""
    try:
        if DecisionSettings.from_environment() is None:
            return
        with redis_connection() as connection:
            evidence_queue(connection).enqueue(
                "app.jobs.decision_shadow.run_shadow",
                str(access.user_id),
                str(access.ledger_id),
                str(proposal_id),
                job_id=f"decision-shadow-{proposal_id}",
                unique=True,
                job_timeout=60,
                result_ttl=3600,
                failure_ttl=86400,
            )
    except DuplicateJobError:
        pass
    except Exception:
        logger.warning('{"event":"decision_shadow_enqueue_failed"}')


def run_shadow(user_id: str, ledger_id: str, proposal_id: str) -> None:
    try:
        settings = DecisionSettings.from_environment()
        if settings is None:
            return
        engine = make_engine(ProvisioningSettings.from_environment())
        try:
            asyncio.run(
                evaluate_shadow(
                    engine=engine,
                    access=LedgerAccess(
                        user_id=UUID(user_id), ledger_id=UUID(ledger_id), role="editor"
                    ),
                    proposal_id=UUID(proposal_id),
                    client=DecisionClient(settings),
                )
            )
        finally:
            engine.dispose()
    except Exception:
        logger.warning('{"event":"decision_shadow_failed"}')
