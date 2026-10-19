"""Bounded bundle orchestration around the authorized PEI-033 file stage."""

import asyncio
import json
import logging
from collections.abc import Iterator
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
from app.extraction.ocr import ExtractionError, create_ocr_provider
from app.extraction.service import extract_evidence_bundle, has_extraction_for_run
from app.models import EvidenceBundle, EvidenceFile, LedgerMembership
from app.models import EvidenceBundleStatus as S
from app.proposals.context import InterpretationContextUnavailable
from app.proposals.semantic import SemanticError, create_semantic_provider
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


async def _process(
    engine: Engine, ledger_id: UUID, bundle_id: UUID, run_id: UUID, final: bool
) -> bool:
    access = _load_access(engine, ledger_id, bundle_id)
    if access is None:
        return False
    if _has_stored_extraction(engine, access, bundle_id, run_id):
        await _interpret(engine, access, bundle_id, run_id)
        return False
    retry = False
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
                        engine=engine,
                        access=access,
                        file_id=file_id,
                        code=code,
                        run_id=run_id,
                    )
                    _log("evidence_preprocessing_failed", ledger_id, bundle_id, code)
        if not retry and _prepare_extraction(engine, access, bundle_id, run_id):
            try:
                await extract_evidence_bundle(
                    engine=engine,
                    storage=storage,
                    access=access,
                    bundle_id=bundle_id,
                    run_id=run_id,
                    provider=create_ocr_provider(),
                )
            except ExtractionError:
                _finish_run(engine, access, bundle_id, run_id)
                _log(
                    "evidence_extraction_failed",
                    ledger_id,
                    bundle_id,
                    "extraction_failed",
                )
                raise EvidenceJobFailed("extraction_failed") from None
    finally:
        if storage is not None:
            await storage.aclose()
    if retry:
        return True
    if _has_stored_extraction(engine, access, bundle_id, run_id):
        await _interpret(engine, access, bundle_id, run_id)
    if _finish_run(engine, access, bundle_id, run_id):
        raise EvidenceJobFailed("preprocessing_failed")
    return False


async def _interpret(
    engine: Engine, access: LedgerAccess, bundle_id: UUID, run_id: UUID
) -> None:
    try:
        await interpret_evidence_bundle(
            engine=engine,
            access=access,
            bundle_id=bundle_id,
            run_id=run_id,
            provider=create_semantic_provider(),
        )
    except SemanticError:
        _finish_run(engine, access, bundle_id, run_id, True)
        _log(
            "evidence_interpretation_failed",
            access.ledger_id,
            bundle_id,
            "semantic_failed",
        )
        raise EvidenceJobFailed("semantic_failed") from None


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
        image = session.scalar(
            select(EvidenceFile.id)
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
                EvidenceFile.media_type.in_(("image/png", "image/jpeg", "image/webp")),
            )
            .limit(1)
        )
        if image is None:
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
) -> bool:
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if bundle.processing_run_id != run_id or bundle.status not in {
            S.PREPROCESSING,
            S.EXTRACTING,
            S.INTERPRETING,
        }:
            return False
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
        return failed


def preprocess_evidence(
    ledger_id: str, bundle_id: str, processing_run_id: str | None = None
) -> Retry | None:
    """RQ entry point: three total attempts, only transient failures are retried."""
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
                if final:
                    raise EvidenceJobFailed("processing_busy")
                return Retry(max=2, interval=[10, 30])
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
    except _TRANSIENT:
        if not final:
            return Retry(max=2, interval=[10, 30])
        _log("evidence_job_failed", ledger, bundle, "preprocessing_failed")
        raise EvidenceJobFailed("preprocessing_failed") from None
    except EvidenceJobFailed:
        raise
    except Exception:
        _log("evidence_job_failed", ledger, bundle, "preprocessing_failed")
        raise EvidenceJobFailed("preprocessing_failed") from None
    finally:
        engine.dispose()


def _run_attempt(
    engine: Engine, ledger: UUID, bundle: UUID, run_id: UUID | None, final: bool
) -> Retry | None:
    claimed = False
    try:
        try:
            access = _load_access(engine, ledger, bundle)
            if access is None:
                return None
            run_id = _start_run(engine, access, bundle, run_id)
            if run_id is None:
                return None
            claimed = True
            retry = asyncio.run(_process(engine, ledger, bundle, run_id, final))
        except (
            LedgerNotFound,
            InsufficientLedgerRole,
            EvidenceNotFound,
            EvidenceTransitionConflict,
        ):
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
                access = _load_access(engine, ledger, bundle) if claimed else None
                if access is not None and run_id is not None:
                    for file_id in _pending_file_ids(engine, access, bundle):
                        mark_preprocessing_failed(
                            engine=engine,
                            access=access,
                            file_id=file_id,
                            code=code,
                            run_id=run_id,
                        )
                    _finish_run(engine, access, bundle, run_id, True)
                raise EvidenceJobFailed("preprocessing_failed") from None
            retry = True
        if retry:
            return Retry(max=2, interval=[10, 30])
        return None
    except EvidenceJobFailed:
        raise
    except Exception:
        _log("evidence_job_failed", ledger, bundle, "preprocessing_failed")
        raise EvidenceJobFailed("preprocessing_failed") from None
