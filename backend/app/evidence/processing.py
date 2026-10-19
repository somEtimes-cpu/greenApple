"""Idempotent, recoverable delivery of a ledger-authorized preprocessing run."""

from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, or_, select, update
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.evidence.state import lock_bundle, transition_bundle, try_processing_lock
from app.jobs.queue import enqueue_preprocess_evidence
from app.models import EvidenceBundle, EvidenceFile
from app.models import EvidenceBundleStatus as S


class EvidenceProcessingUnavailable(Exception):
    code = "evidence_processing_unavailable"


class EvidenceProcessingResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    status: S
    complete: bool = Field(default=False, exclude=True)


def files_need_processing(session: Session, ledger_id: UUID, bundle_id: UUID) -> bool:
    return (
        session.scalar(
            select(EvidenceFile.id)
            .where(
                EvidenceFile.ledger_id == ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
                EvidenceFile.media_type != "application/pdf",
                or_(
                    EvidenceFile.preprocessing_failure_code.is_not(None),
                    EvidenceFile.original_storage_key.is_not(None),
                    EvidenceFile.archival_storage_key.is_(None),
                    EvidenceFile.processing_storage_key.is_(None),
                    EvidenceFile.thumbnail_storage_key.is_(None),
                ),
            )
            .limit(1)
        )
        is not None
    )


def _queue_run(session: Session, access: LedgerAccess, bundle: EvidenceBundle) -> UUID:
    run_id = uuid4()
    transition_bundle(
        session=session,
        access=access,
        bundle_id=bundle.id,
        expected=bundle.status,
        target=S.QUEUED,
        run_id=bundle.processing_run_id,
        new_run_id=run_id,
    )
    session.execute(
        update(EvidenceFile)
        .where(
            EvidenceFile.ledger_id == access.ledger_id,
            EvidenceFile.evidence_bundle_id == bundle.id,
            EvidenceFile.preprocessing_failure_code.is_not(None),
        )
        .values(preprocessing_failure_code=None)
    )
    return run_id


def request_evidence_processing(
    *, engine: Engine, access: LedgerAccess, bundle_id: UUID
) -> EvidenceProcessingResult:
    # The second iteration repairs a terminal job whose final DB write was lost.
    for _ in range(2):
        run_id: UUID | None
        with Session(engine) as session, session.begin():
            bundle = lock_bundle(session, access, bundle_id)
            if bundle.status not in {
                S.UPLOADED,
                S.QUEUED,
                S.PREPROCESSING,
                S.EXTRACTING,
                S.INTERPRETING,
                S.REVIEW_REQUIRED,
                S.FAILED,
            }:
                return EvidenceProcessingResult(
                    id=bundle_id,
                    status=bundle.status,
                    complete=bundle.status in {S.REVIEW_REQUIRED, S.READY, S.SAVED},
                )
            if bundle.status == S.UPLOADED and not files_need_processing(
                session, access.ledger_id, bundle_id
            ):
                return EvidenceProcessingResult(
                    id=bundle_id, status=S.UPLOADED, complete=True
                )
            if bundle.status in {
                S.PREPROCESSING,
                S.EXTRACTING,
                S.INTERPRETING,
            } and not try_processing_lock(session, bundle_id):
                return EvidenceProcessingResult(id=bundle_id, status=bundle.status)
            if bundle.status in {S.UPLOADED, S.FAILED, S.REVIEW_REQUIRED}:
                if bundle.status == S.UPLOADED and not try_processing_lock(
                    session, bundle_id
                ):
                    return EvidenceProcessingResult(id=bundle_id, status=bundle.status)
                run_id = _queue_run(session, access, bundle)
            else:
                run_id = bundle.processing_run_id
                if run_id is None:
                    # An old two-ID job may still be running during deployment.
                    if not try_processing_lock(session, bundle_id):
                        return EvidenceProcessingResult(
                            id=bundle_id, status=bundle.status
                        )
                    transition_bundle(
                        session=session,
                        access=access,
                        bundle_id=bundle_id,
                        expected=bundle.status,
                        target=S.FAILED,
                        run_id=None,
                        failure_reason="processing_interrupted",
                    )
                    session.refresh(bundle)
                    run_id = _queue_run(session, access, bundle)
        try:
            active = enqueue_preprocess_evidence(
                ledger_id=access.ledger_id, bundle_id=bundle_id, run_id=run_id
            )
        except Exception:
            with Session(engine) as session, session.begin():
                bundle = lock_bundle(session, access, bundle_id)
                if bundle.status == S.QUEUED and bundle.processing_run_id == run_id:
                    transition_bundle(
                        session=session,
                        access=access,
                        bundle_id=bundle_id,
                        expected=S.QUEUED,
                        target=S.FAILED,
                        run_id=run_id,
                        failure_reason="queue_unavailable",
                    )
            raise EvidenceProcessingUnavailable from None
        with Session(engine) as session, session.begin():
            bundle = lock_bundle(session, access, bundle_id)
            result = EvidenceProcessingResult(id=bundle_id, status=bundle.status)
            if (
                active
                or bundle.processing_run_id != run_id
                or bundle.status
                not in {S.QUEUED, S.PREPROCESSING, S.EXTRACTING, S.INTERPRETING}
                or not try_processing_lock(session, bundle_id)
            ):
                return result.model_copy(
                    update={
                        "complete": bundle.status in {S.UPLOADED, S.REVIEW_REQUIRED}
                    }
                )
            pending = files_need_processing(session, access.ledger_id, bundle_id)
            images = session.scalar(
                select(EvidenceFile.id)
                .where(
                    EvidenceFile.ledger_id == access.ledger_id,
                    EvidenceFile.evidence_bundle_id == bundle_id,
                    EvidenceFile.media_type != "application/pdf",
                )
                .limit(1)
            )
            # Extracted-only images still require semantic publication.
            pending = pending or images is not None or bundle.status == S.INTERPRETING
            if not pending:
                completed_from = bundle.status
                if bundle.status == S.QUEUED:
                    transition_bundle(
                        session=session,
                        access=access,
                        bundle_id=bundle_id,
                        expected=S.QUEUED,
                        target=S.PREPROCESSING,
                        run_id=run_id,
                    )
                    completed_from = S.PREPROCESSING
                transition_bundle(
                    session=session,
                    access=access,
                    bundle_id=bundle_id,
                    expected=completed_from,
                    target=S.UPLOADED,
                    run_id=run_id,
                )
                return EvidenceProcessingResult(
                    id=bundle_id, status=S.UPLOADED, complete=True
                )
            transition_bundle(
                session=session,
                access=access,
                bundle_id=bundle_id,
                expected=bundle.status,
                target=S.FAILED,
                run_id=run_id,
                failure_reason="processing_interrupted",
            )
    raise EvidenceProcessingUnavailable
