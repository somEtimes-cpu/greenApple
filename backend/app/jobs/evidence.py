"""Bounded bundle orchestration around the authorized PEI-033 file stage."""

import asyncio
import json
import logging
from collections.abc import Iterator
from uuid import UUID

from rq import Retry, get_current_job
from sqlalchemy import Engine, select
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.evidence_preprocessing import EvidencePreprocessingError
from app.evidence_preprocessing_service import (
    EvidencePreprocessingBusy,
    mark_preprocessing_failed,
    preprocess_evidence_file,
)
from app.evidence_service import EvidenceNotFound
from app.models import EvidenceBundle, EvidenceFile, LedgerMembership
from app.provisioning.settings import ProvisioningSettings, make_engine
from app.storage import (
    EvidenceHashMismatch,
    EvidenceObjectNotFound,
    EvidenceStorageUnavailable,
)
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

logger = logging.getLogger(__name__)
_TRANSIENT = (
    EvidenceStorageUnavailable,
    OperationalError,
    InterfaceError,
    TimeoutError,
    EvidencePreprocessingBusy,
)


class EvidenceJobFailed(Exception):
    """Sanitized RQ failure; never retain source exception text."""


def _log(event: str, ledger_id: UUID, bundle_id: UUID, code: str) -> None:
    logger.warning(
        json.dumps(
            {
                "event": event,
                "ledger_id": str(ledger_id),
                "bundle_id": str(bundle_id),
                "reason_code": code,
            }
        )
    )


def _load_access(
    engine: Engine, ledger_id: UUID, bundle_id: UUID
) -> LedgerAccess | None:
    with Session(engine) as session:
        row = session.execute(
            select(EvidenceBundle.created_by_user_id, LedgerMembership.role)
            .join(
                LedgerMembership,
                (LedgerMembership.ledger_id == EvidenceBundle.ledger_id)
                & (LedgerMembership.user_id == EvidenceBundle.created_by_user_id),
            )
            .where(
                EvidenceBundle.ledger_id == ledger_id,
                EvidenceBundle.id == bundle_id,
                LedgerMembership.role.in_(("owner", "editor")),
            )
        ).one_or_none()
        return (
            LedgerAccess(user_id=row[0], ledger_id=ledger_id, role=row[1])
            if row
            else None
        )


def _pending_file_ids(
    engine: Engine, access: LedgerAccess, bundle_id: UUID
) -> Iterator[UUID]:
    after: UUID | None = None
    while True:
        with Session(engine) as session:
            query = select(EvidenceFile.id).where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
                EvidenceFile.media_type != "application/pdf",
                EvidenceFile.preprocessing_failure_code.is_(None),
                (
                    EvidenceFile.original_storage_key.is_not(None)
                    | EvidenceFile.archival_storage_key.is_(None)
                    | EvidenceFile.processing_storage_key.is_(None)
                    | EvidenceFile.thumbnail_storage_key.is_(None)
                ),
            )
            if after is not None:
                query = query.where(EvidenceFile.id > after)
            ids = list(session.scalars(query.order_by(EvidenceFile.id).limit(100)))
        if not ids:
            return
        yield from ids
        after = ids[-1]


def _reason(error: Exception) -> str:
    if isinstance(error, EvidenceStorageUnavailable):
        return "storage_unavailable"
    if isinstance(error, (OperationalError, InterfaceError, TimeoutError)):
        return "database_unavailable"
    if isinstance(error, EvidencePreprocessingBusy):
        return "processing_busy"
    if isinstance(
        error,
        (EvidencePreprocessingError, EvidenceHashMismatch, EvidenceObjectNotFound),
    ):
        return "invalid_content"
    return "processing_failed"


async def _process(
    engine: Engine, ledger_id: UUID, bundle_id: UUID, final: bool
) -> bool:
    access = _load_access(engine, ledger_id, bundle_id)
    if access is None:
        return False
    retry = False
    failed = False
    storage = None
    try:
        storage = await S3EvidenceStorage.open(
            EvidenceStorageSettings.from_environment()
        )
        for file_id in _pending_file_ids(engine, access, bundle_id):
            try:
                await preprocess_evidence_file(
                    engine=engine, storage=storage, access=access, file_id=file_id
                )
            except (LedgerNotFound, InsufficientLedgerRole, EvidenceNotFound):
                return False
            except Exception as error:
                code = _reason(error)
                if isinstance(error, _TRANSIENT) and not final:
                    retry = True
                    _log("evidence_preprocessing_retry", ledger_id, bundle_id, code)
                else:
                    mark_preprocessing_failed(
                        engine=engine, access=access, file_id=file_id, code=code
                    )
                    failed = True
                    _log("evidence_preprocessing_failed", ledger_id, bundle_id, code)
    finally:
        if storage is not None:
            await storage.aclose()
    if retry:
        return True
    if failed:
        raise EvidenceJobFailed("preprocessing_failed")
    return False


def preprocess_evidence(ledger_id: str, bundle_id: str) -> Retry | None:
    """RQ entry point: three total attempts, only transient failures are retried."""
    ledger, bundle = UUID(ledger_id), UUID(bundle_id)
    job = get_current_job()
    final = job is not None and (job.number_of_retries or 0) >= 2
    engine = make_engine(ProvisioningSettings.from_environment())
    try:
        try:
            retry = asyncio.run(_process(engine, ledger, bundle, final))
        except (LedgerNotFound, InsufficientLedgerRole, EvidenceNotFound):
            return None
        except _TRANSIENT as error:
            code = _reason(error)
            _log(
                "evidence_preprocessing_failed"
                if final
                else "evidence_preprocessing_retry",
                ledger,
                bundle,
                code,
            )
            if final:
                access = _load_access(engine, ledger, bundle)
                if access is not None:
                    for file_id in _pending_file_ids(engine, access, bundle):
                        mark_preprocessing_failed(
                            engine=engine, access=access, file_id=file_id, code=code
                        )
                raise EvidenceJobFailed("preprocessing_failed") from None
            retry = True
        if retry:
            return Retry(max=2, interval=[10, 30])
        return None
    except Exception:
        _log("evidence_job_failed", ledger, bundle, "preprocessing_failed")
        raise EvidenceJobFailed("preprocessing_failed") from None
    finally:
        engine.dispose()
