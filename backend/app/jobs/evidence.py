"""Run-fenced preprocessing, extraction and interpretation for an evidence bundle."""

import asyncio
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Literal
from uuid import UUID, uuid4, uuid5

from rq import Retry, get_current_job
from sqlalchemy import BigInteger, Engine, cast, func, select
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.evidence.preprocessing import EvidencePreprocessingError
from app.evidence.preprocessing_service import (
    EvidencePreprocessingBusy,
    mark_preprocessing_failed,
    preprocess_evidence_file,
)
from app.evidence.processing import files_need_processing
from app.evidence.service import EvidenceNotFound
from app.evidence.state import (
    EvidenceTransitionConflict,
    bundle_lock_key,
    lock_bundle,
    transition_bundle,
)
from app.extraction.ocr import (
    ExtractionError,
    ExtractionUnavailable,
    create_ocr_provider,
)
from app.extraction.service import extract_evidence_bundle, has_extraction_for_run
from app.models import EvidenceBundle, EvidenceFile, LedgerMembership
from app.models import EvidenceBundleStatus as S
from app.monitoring.failures import failure_cause, failure_site
from app.proposals.context import InterpretationContextUnavailable
from app.proposals.semantic import (
    SemanticError,
    SemanticUnavailable,
    create_semantic_provider,
)
from app.proposals.service import interpret_evidence_bundle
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
    InterpretationContextUnavailable,
)


class EvidenceJobFailed(Exception):
    """Sanitized RQ failure; never retain source exception text."""


class Outcome(Enum):
    DONE = auto()
    SKIPPED = auto()
    RETRY = auto()
    FAILED = auto()


@dataclass(frozen=True)
class _Failure:
    outcome: Outcome
    reason: str = "preprocessing_failed"
    public_code: str = "preprocessing_failed"
    event: str | None = None
    interrupted: bool = False
    at: str | None = None
    cause: str | None = None

    def log(self, ledger_id: UUID, bundle_id: UUID) -> None:
        if self.event is not None:
            logger.warning(
                json.dumps(
                    {
                        "event": self.event,
                        "ledger_id": str(ledger_id),
                        "bundle_id": str(bundle_id),
                        "reason_code": self.reason,
                        # Where and what kind, never the message: see failures.py.
                        "at": self.at,
                        "cause": self.cause,
                    }
                )
            )


def _classify_error(
    error: Exception,
    final: bool,
    boundary: Literal["file", "extract", "interpret", "attempt", "entry", "lock"],
) -> _Failure:
    return replace(
        _policy(error, final, boundary),
        at=failure_site(error),
        cause=failure_cause(error),
    )


def _policy(
    error: Exception,
    final: bool,
    boundary: Literal["file", "extract", "interpret", "attempt", "entry", "lock"],
) -> _Failure:
    """Preserve each boundary's public failure and logging contract in one policy."""
    if boundary == "lock":
        return _Failure(
            Outcome.FAILED if final else Outcome.RETRY, public_code="processing_busy"
        )
    if boundary == "attempt" and isinstance(
        error,
        (
            LedgerNotFound,
            InsufficientLedgerRole,
            EvidenceNotFound,
            EvidenceTransitionConflict,
        ),
    ):
        return _Failure(Outcome.DONE)
    if boundary == "extract" and isinstance(error, ExtractionError):
        retry = isinstance(error, ExtractionUnavailable) and not final
        return _Failure(
            Outcome.RETRY if retry else Outcome.FAILED,
            "extraction_failed",
            "extraction_failed",
            "evidence_extraction_retry" if retry else "evidence_extraction_failed",
        )
    if boundary == "interpret" and isinstance(error, SemanticError):
        retry = isinstance(error, SemanticUnavailable) and not final
        return _Failure(
            Outcome.RETRY if retry else Outcome.FAILED,
            "semantic_failed",
            "semantic_failed",
            "evidence_interpretation_retry"
            if retry
            else "evidence_interpretation_failed",
        )
    transient = isinstance(error, _TRANSIENT)
    outcome = Outcome.RETRY if transient and not final else Outcome.FAILED
    if boundary == "file" or (boundary == "attempt" and transient):
        return _Failure(
            outcome,
            reason=_reason(error),
            event="evidence_preprocessing_retry"
            if outcome == Outcome.RETRY
            else "evidence_preprocessing_failed",
            interrupted=boundary == "attempt" and final,
        )
    return _Failure(
        outcome, event="evidence_job_failed" if outcome == Outcome.FAILED else None
    )


def _load_access(
    engine: Engine, ledger_id: UUID, bundle_id: UUID
) -> LedgerAccess | None:
    with Session(engine) as session:
        row = session.execute(
            select(LedgerMembership.user_id, LedgerMembership.role)
            .select_from(EvidenceBundle)
            .join(
                LedgerMembership,
                LedgerMembership.ledger_id == EvidenceBundle.ledger_id,
            )
            .where(
                EvidenceBundle.ledger_id == ledger_id,
                EvidenceBundle.id == bundle_id,
                LedgerMembership.role.in_(("owner", "editor")),
            )
            .order_by(
                (LedgerMembership.user_id != EvidenceBundle.created_by_user_id),
                LedgerMembership.user_id,
            )
            .limit(1)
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
    if isinstance(
        error,
        (
            OperationalError,
            InterfaceError,
            TimeoutError,
            InterpretationContextUnavailable,
        ),
    ):
        return "database_unavailable"
    if isinstance(error, EvidencePreprocessingBusy):
        return "processing_busy"
    if isinstance(
        error,
        (EvidencePreprocessingError, EvidenceHashMismatch, EvidenceObjectNotFound),
    ):
        return "invalid_content"
    return "processing_failed"


async def _run_pipeline(
    engine: Engine, ledger_id: UUID, bundle_id: UUID, run_id: UUID | None, final: bool
) -> Outcome:
    """Keep stage order visible while each service owns its short transactions."""
    claimed = False
    try:
        access = _load_access(engine, ledger_id, bundle_id)
        if access is None:
            return Outcome.DONE
        run_id = _start_run(engine, access, bundle_id, run_id)
        if run_id is None:
            return Outcome.DONE
        claimed = True
        # Claiming releases the membership lock; a replacement editor may now own work.
        access = _load_access(engine, ledger_id, bundle_id)
        if access is None:
            return Outcome.DONE
        if _has_stored_extraction(engine, access, bundle_id, run_id):
            return await _interpret(engine, access, bundle_id, run_id, final)
        storage = await S3EvidenceStorage.open(
            EvidenceStorageSettings.from_environment()
        )
        try:
            outcome = await _preprocess_files(
                engine, storage, access, bundle_id, run_id, final
            )
            if outcome == Outcome.RETRY:
                return outcome
            outcome = await _extract(engine, storage, access, bundle_id, run_id, final)
            if outcome == Outcome.RETRY:
                return outcome
        finally:
            await storage.aclose()
        # Cleanup can overlap revocation; recheck before constructing the provider.
        if _has_stored_extraction(engine, access, bundle_id, run_id):
            outcome = await _interpret(engine, access, bundle_id, run_id, final)
            if outcome == Outcome.RETRY:
                return outcome
        return _finish_run(engine, access, bundle_id, run_id)
    except EvidenceJobFailed:
        raise
    except Exception as error:
        failure = _classify_error(error, final, "attempt")
        failure.log(ledger_id, bundle_id)
        if failure.interrupted and claimed and run_id is not None:
            # Failure recovery also permits another current editor after revocation.
            access = _load_access(engine, ledger_id, bundle_id)
            if access is not None:
                for file_id in _pending_file_ids(engine, access, bundle_id):
                    mark_preprocessing_failed(
                        engine=engine,
                        access=access,
                        file_id=file_id,
                        code=failure.reason,
                        run_id=run_id,
                    )
                _finish_run(engine, access, bundle_id, run_id, True)
        return failure.outcome


async def _preprocess_files(
    engine: Engine,
    storage: S3EvidenceStorage,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    final: bool,
) -> Outcome:
    """Continue independent files even when one file must retry or fail."""
    outcome = Outcome.DONE
    for file_id in _pending_file_ids(engine, access, bundle_id):
        try:
            await preprocess_evidence_file(
                engine=engine, storage=storage, access=access, file_id=file_id
            )
        except (LedgerNotFound, InsufficientLedgerRole, EvidenceNotFound):
            raise
        except Exception as error:
            failure = _classify_error(error, final, "file")
            if failure.outcome == Outcome.RETRY:
                outcome = Outcome.RETRY
            else:
                mark_preprocessing_failed(
                    engine=engine,
                    access=access,
                    file_id=file_id,
                    code=failure.reason,
                    run_id=run_id,
                )
            failure.log(access.ledger_id, bundle_id)
    return outcome


async def _extract(
    engine: Engine,
    storage: S3EvidenceStorage,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    final: bool,
) -> Outcome:
    """Skip ineligible bundles and persist extraction before closing storage."""
    if not _prepare_extraction(engine, access, bundle_id, run_id):
        return Outcome.SKIPPED
    try:
        await extract_evidence_bundle(
            engine=engine,
            storage=storage,
            access=access,
            bundle_id=bundle_id,
            run_id=run_id,
            provider=create_ocr_provider(),
        )
    except ExtractionError as error:
        failure = _classify_error(error, final, "extract")
        if failure.outcome == Outcome.RETRY:
            failure.log(access.ledger_id, bundle_id)
            return failure.outcome
        _finish_run(engine, access, bundle_id, run_id)
        failure.log(access.ledger_id, bundle_id)
        raise EvidenceJobFailed(failure.public_code) from None
    return Outcome.DONE


async def _interpret(
    engine: Engine, access: LedgerAccess, bundle_id: UUID, run_id: UUID, final: bool
) -> Outcome:
    """Publish only through the service's membership and processing-run fences."""
    try:
        await interpret_evidence_bundle(
            engine=engine,
            access=access,
            bundle_id=bundle_id,
            run_id=run_id,
            provider=create_semantic_provider(),
        )
    except SemanticError as error:
        failure = _classify_error(error, final, "interpret")
        if failure.outcome == Outcome.RETRY:
            failure.log(access.ledger_id, bundle_id)
            return failure.outcome
        _finish_run(engine, access, bundle_id, run_id, True)
        failure.log(access.ledger_id, bundle_id)
        raise EvidenceJobFailed(failure.public_code) from None
    return Outcome.DONE


def _start_run(
    engine: Engine, access: LedgerAccess, bundle_id: UUID, run_id: UUID | None
) -> UUID | None:
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if run_id is None:
            # PEI-040 jobs have two IDs and may predate the additive run column.
            if bundle.status != S.UPLOADED or not files_need_processing(
                session, access.ledger_id, bundle_id
            ):
                return None
            run_id = uuid4()
            transition_bundle(
                session=session,
                access=access,
                bundle_id=bundle_id,
                expected=S.UPLOADED,
                target=S.QUEUED,
                run_id=bundle.processing_run_id,
                new_run_id=run_id,
            )
        elif bundle.processing_run_id != run_id:
            if bundle.processing_run_id is not None or bundle.status != S.UPLOADED:
                return None
            if not files_need_processing(session, access.ledger_id, bundle_id):
                return None
            transition_bundle(
                session=session,
                access=access,
                bundle_id=bundle_id,
                expected=S.UPLOADED,
                target=S.QUEUED,
                run_id=None,
                new_run_id=run_id,
            )
        elif bundle.status in {S.PREPROCESSING, S.EXTRACTING, S.INTERPRETING}:
            return run_id
        elif bundle.status != S.QUEUED:
            return None
        transition_bundle(
            session=session,
            access=access,
            bundle_id=bundle_id,
            expected=S.QUEUED,
            target=S.PREPROCESSING,
            run_id=run_id,
        )
        return run_id


def _has_stored_extraction(
    engine: Engine, access: LedgerAccess, bundle_id: UUID, run_id: UUID
) -> bool:
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        return (
            bundle.status in {S.EXTRACTING, S.INTERPRETING}
            and bundle.processing_run_id == run_id
            and has_extraction_for_run(session, access.ledger_id, bundle_id, run_id)
        )


def _prepare_extraction(
    engine: Engine, access: LedgerAccess, bundle_id: UUID, run_id: UUID
) -> bool:
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if bundle.processing_run_id != run_id:
            return False
        if bundle.status == S.EXTRACTING:
            return True
        if bundle.status != S.PREPROCESSING or files_need_processing(
            session, access.ledger_id, bundle_id
        ):
            return False
        evidence_file = session.scalar(
            select(EvidenceFile.id)
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
            )
            .limit(1)
        )
        if evidence_file is None:
            return False
        transition_bundle(
            session=session,
            access=access,
            bundle_id=bundle_id,
            expected=S.PREPROCESSING,
            target=S.EXTRACTING,
            run_id=run_id,
        )
        return True


def _finish_run(
    engine: Engine,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    interrupted: bool = False,
) -> Outcome:
    """Derive completion from durable state, never a stale per-file failure flag."""
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if bundle.processing_run_id != run_id or bundle.status not in {
            S.PREPROCESSING,
            S.EXTRACTING,
            S.INTERPRETING,
        }:
            return Outcome.DONE
        if bundle.status == S.INTERPRETING:
            failed, code = True, "semantic_failed"
        elif bundle.status == S.EXTRACTING:
            failed = interrupted or not has_extraction_for_run(
                session, access.ledger_id, bundle_id, run_id
            )
            code = "extraction_failed"
        else:
            failed = interrupted or files_need_processing(
                session, access.ledger_id, bundle_id
            )
            code = "preprocessing_failed"
        transition_bundle(
            session=session,
            access=access,
            bundle_id=bundle_id,
            expected=bundle.status,
            target=S.FAILED if failed else S.UPLOADED,
            run_id=run_id,
            failure_reason=code if failed else None,
        )
        return Outcome.FAILED if failed else Outcome.DONE


def preprocess_evidence(
    ledger_id: str, bundle_id: str, processing_run_id: str | None = None
) -> Retry | None:
    """Run the whole preprocessing, extraction and interpretation pipeline."""
    ledger, bundle = UUID(ledger_id), UUID(bundle_id)
    run_id = UUID(processing_run_id) if processing_run_id else None
    job = get_current_job()
    if run_id is None and job is not None:
        # Old two-ID RQ jobs need the same fence on every scheduled retry.
        run_id = uuid5(bundle, job.id)
    final = job is not None and (job.number_of_retries or 0) >= 2
    engine = make_engine(ProvisioningSettings.from_environment())
    try:
        with engine.connect() as connection:
            locked = bool(
                connection.scalar(
                    select(
                        func.pg_try_advisory_lock(
                            cast(bundle_lock_key(bundle), BigInteger)
                        )
                    )
                )
            )
            connection.commit()
            if not locked:
                failure = _classify_error(EvidencePreprocessingBusy(), final, "lock")
                return _rq_result(failure.outcome, failure.public_code)
            try:
                return _run_attempt(engine, ledger, bundle, run_id, final)
            finally:
                try:
                    connection.scalar(
                        select(
                            func.pg_advisory_unlock(
                                cast(bundle_lock_key(bundle), BigInteger)
                            )
                        )
                    )
                    connection.commit()
                except BaseException:
                    connection.invalidate()
                    raise
    except EvidenceJobFailed:
        raise
    except Exception as error:
        failure = _classify_error(error, final, "entry")
        failure.log(ledger, bundle)
        return _rq_result(failure.outcome, failure.public_code)
    finally:
        engine.dispose()


def _run_attempt(
    engine: Engine, ledger: UUID, bundle: UUID, run_id: UUID | None, final: bool
) -> Retry | None:
    """Sanitize recovery failures before they escape to RQ."""
    try:
        outcome = asyncio.run(_run_pipeline(engine, ledger, bundle, run_id, final))
    except EvidenceJobFailed:
        raise
    except Exception as error:
        # Recovery failures are terminal, as before; never retry failed cleanup.
        failure = _classify_error(error, True, "entry")
        failure.log(ledger, bundle)
        return _rq_result(failure.outcome, failure.public_code)
    return _rq_result(outcome)


def _rq_result(outcome: Outcome, code: str = "preprocessing_failed") -> Retry | None:
    """Translate named outcomes to the frozen RQ return and exception contract."""
    if outcome == Outcome.RETRY:
        return Retry(max=2, interval=[10, 30])
    if outcome == Outcome.FAILED:
        raise EvidenceJobFailed(code) from None
    return None
