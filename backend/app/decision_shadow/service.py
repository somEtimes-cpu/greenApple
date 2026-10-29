"""Independent shadow observation lifecycle; no proposal/transaction writes."""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid4

from sqlalchemy import Engine, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.decision_shadow.client import (
    DecisionClient,
    DecisionResponse,
    DecisionUnavailable,
)
from app.decision_shadow.inputs import shadow_state
from app.evidence.state import lock_evidence_membership
from app.extraction.contracts import DocumentExtraction
from app.models import (
    DecisionShadowResult,
    DocumentExtractionRecord,
    TransactionProposal,
)
from app.proposals.context import build_interpretation_context
from app.proposals.semantic_contracts import InterpretationContext, SemanticProposal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ShadowOptions:
    categories: dict[str, UUID]
    criteria: dict[str, str]
    truncated: bool


def shadow_options(
    context: InterpretationContext, direction: str | None
) -> ShadowOptions:
    eligible = [
        category
        for category in context.categories
        if direction in {"inflow", "outflow"}
        and category.direction_scope in {direction, "both"}
    ]
    selected = eligible[:50]
    return ShadowOptions(
        categories={f"c{i}": c.id for i, c in enumerate(selected)},
        criteria={f"c{i}": c.name for i, c in enumerate(selected)},
        truncated=context.categories_truncated or len(eligible) > 50,
    )


@dataclass(frozen=True, repr=False)
class _PublishedInput:
    candidate: str
    extraction: str | None
    origin: str


def _claim(
    engine: Engine, access: LedgerAccess, proposal_id: UUID, model: str
) -> _PublishedInput | None:
    with Session(engine) as session, session.begin():
        lock_evidence_membership(session, access)
        proposal = session.execute(
            select(
                TransactionProposal.normalized_candidate,
                TransactionProposal.document_extraction_id,
                TransactionProposal.origin,
            ).where(
                TransactionProposal.ledger_id == access.ledger_id,
                TransactionProposal.id == proposal_id,
            )
        ).one_or_none()
        if proposal is None:
            return None
        claimed = session.scalar(
            insert(DecisionShadowResult)
            .values(
                id=uuid4(),
                ledger_id=access.ledger_id,
                proposal_id=proposal_id,
                model=model,
                status="failed",
                options_count=0,
                truncated=False,
                latency_ms=0,
            )
            .on_conflict_do_nothing(index_elements=["proposal_id"])
            .returning(DecisionShadowResult.id)
        )
        if claimed is None:
            return None
        extraction = (
            session.scalar(
                select(DocumentExtractionRecord.normalized_output).where(
                    DocumentExtractionRecord.ledger_id == access.ledger_id,
                    DocumentExtractionRecord.id == proposal.document_extraction_id,
                )
            )
            if proposal.origin == "evidence"
            and proposal.document_extraction_id is not None
            else None
        )
        return _PublishedInput(
            candidate=json.dumps(proposal.normalized_candidate),
            extraction=json.dumps(extraction) if extraction is not None else None,
            origin=proposal.origin,
        )


def _record(
    engine: Engine,
    access: LedgerAccess,
    proposal_id: UUID,
    *,
    options: ShadowOptions,
    status: str,
    latency_ms: int,
    result: DecisionResponse | None = None,
) -> None:
    answer = result.answers.category if result else None
    with Session(engine) as session, session.begin():
        lock_evidence_membership(session, access)
        session.execute(
            update(DecisionShadowResult)
            .where(
                DecisionShadowResult.ledger_id == access.ledger_id,
                DecisionShadowResult.proposal_id == proposal_id,
            )
            .values(
                status=status,
                options_count=len(options.categories),
                truncated=options.truncated,
                latency_ms=latency_ms,
                choice_category_id=options.categories[answer.choice]
                if answer
                else None,
                probability=answer.probabilities[answer.choice] if answer else None,
                confidence=answer.confidence if answer else None,
                input_tokens=result.usage.input_tokens if result else None,
                cost=result.usage.cost if result else None,
            )
        )


async def evaluate_shadow(
    *, engine: Engine, access: LedgerAccess, proposal_id: UUID, client: DecisionClient
) -> None:
    """Failure is contained here as well as at the RQ entry boundary."""
    started = monotonic()
    options = ShadowOptions({}, {}, False)
    claimed = False
    try:
        source = _claim(engine, access, proposal_id, client.settings.model)
        if source is None:
            return
        claimed = True
        candidate = SemanticProposal.model_validate_json(source.candidate)
        extraction = (
            DocumentExtraction.model_validate_json(source.extraction)
            if source.extraction
            else None
        )
        with Session(engine) as session:
            context = build_interpretation_context(
                session, access=access, now=datetime.now(UTC), merchant_hint=None
            )
        options = shadow_options(context, candidate.transaction.direction)
        state = shadow_state(
            origin=source.origin,
            extraction=extraction,
            candidate=candidate,
        )
        # This short write rechecks membership after context loading and before IO.
        _record(
            engine,
            access,
            proposal_id,
            options=options,
            status="skipped"
            if len(options.criteria) < 2 or state is None
            else "failed",
            latency_ms=0,
        )
        if len(options.criteria) < 2 or state is None:
            return
        try:
            result = await client.decide(state=state, criteria=options.criteria)
        except DecisionUnavailable:
            await asyncio.sleep(0.5)
            # Recheck authorization before the single transient retry.
            _record(
                engine,
                access,
                proposal_id,
                options=options,
                status="failed",
                latency_ms=0,
            )
            result = await client.decide(state=state, criteria=options.criteria)
        _record(
            engine,
            access,
            proposal_id,
            options=options,
            status="ok",
            latency_ms=int((monotonic() - started) * 1000),
            result=result,
        )
    except Exception:
        logger.warning('{"event":"decision_shadow_failed"}')
        if claimed:
            try:
                _record(
                    engine,
                    access,
                    proposal_id,
                    options=options,
                    status="failed",
                    latency_ms=int((monotonic() - started) * 1000),
                )
            except Exception:
                logger.warning('{"event":"decision_shadow_storage_failed"}')
