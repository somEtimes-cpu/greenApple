"""Own bundle transitions, run fencing, and the pre-extraction reorder boundary."""

from uuid import UUID, uuid5

from sqlalchemy import BigInteger, cast, func, select, update
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.evidence_contracts import EvidenceNotFound, EvidenceReorderError
from app.models import EvidenceBundle, LedgerMembership
from app.models import EvidenceBundleStatus as S

INITIAL_STATUS = S.UPLOADED
TRANSITIONS: dict[S, frozenset[S]] = {
    S.UPLOADED: frozenset({S.QUEUED}),
    S.QUEUED: frozenset({S.PREPROCESSING, S.FAILED}),
    S.PREPROCESSING: frozenset({S.EXTRACTING, S.UPLOADED, S.FAILED}),
    S.FAILED: frozenset({S.QUEUED}),
    S.EXTRACTING: frozenset({S.UPLOADED, S.INTERPRETING, S.FAILED}),
    S.INTERPRETING: frozenset({S.REVIEW_REQUIRED, S.FAILED}),
    S.REVIEW_REQUIRED: frozenset({S.QUEUED, S.SAVED}),
    S.READY: frozenset(),
    S.SAVED: frozenset(),
}


class EvidenceTransitionError(Exception):
    code = "evidence_transition_conflict"


class EvidenceTransitionConflict(EvidenceTransitionError):
    """Another status writer or processing generation won."""


def validate_transition(before: S, after: S) -> None:
    if after not in TRANSITIONS[before]:
        raise EvidenceTransitionError


def require_reorderable(status: S) -> None:
    if status not in {S.UPLOADED, S.QUEUED, S.PREPROCESSING}:
        raise EvidenceReorderError("evidence_bundle_not_reorderable")


def lock_evidence_membership(session: Session, access: LedgerAccess) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    connection = session.connection()
    connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
    role = session.scalar(
        select(LedgerMembership.role)
        .where(
            LedgerMembership.ledger_id == access.ledger_id,
            LedgerMembership.user_id == access.user_id,
        )
        .with_for_update(read=True)
    )
    if role is None:
        raise LedgerNotFound
    require_minimum_role(
        access=access.model_copy(update={"role": role}), minimum_role="editor"
    )


def lock_bundle(
    session: Session, access: LedgerAccess, bundle_id: UUID
) -> EvidenceBundle:
    lock_evidence_membership(session, access)
    bundle = session.scalar(
        select(EvidenceBundle)
        .where(
            EvidenceBundle.ledger_id == access.ledger_id,
            EvidenceBundle.id == bundle_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if bundle is None:
        raise EvidenceNotFound
    return bundle


def bundle_lock_key(bundle_id: UUID) -> int:
    # A separate namespace avoids collisions with the PEI-033 per-file locks.
    return uuid5(bundle_id, "evidence-preprocessing").int & ((1 << 63) - 1)


def try_processing_lock(session: Session, bundle_id: UUID) -> bool:
    return bool(
        session.scalar(
            select(
                func.pg_try_advisory_xact_lock(
                    cast(bundle_lock_key(bundle_id), BigInteger)
                )
            )
        )
    )


def transition_bundle(
    *,
    session: Session,
    access: LedgerAccess,
    bundle_id: UUID,
    expected: S,
    target: S,
    run_id: UUID | None,
    new_run_id: UUID | None = None,
    failure_reason: str | None = None,
) -> None:
    """Caller owns the transaction; compare status AND run to reject stale writes."""
    validate_transition(expected, target)
    if target == S.QUEUED and new_run_id is None:
        raise ValueError("A queued bundle requires a processing run")
    lock_evidence_membership(session, access)
    values: dict[str, object] = {
        "status": target,
        "updated_at": func.now(),
        "failure_reason": failure_reason if target == S.FAILED else None,
    }
    if target == S.QUEUED:
        values.update(
            processing_run_id=new_run_id,
            processing_started_at=None,
            processing_completed_at=None,
        )
    elif target == S.PREPROCESSING:
        values["processing_started_at"] = func.now()
    elif target in {S.UPLOADED, S.REVIEW_REQUIRED, S.FAILED}:
        values["processing_completed_at"] = func.now()
    changed = session.scalar(
        update(EvidenceBundle)
        .where(
            EvidenceBundle.ledger_id == access.ledger_id,
            EvidenceBundle.id == bundle_id,
            EvidenceBundle.status == expected,
            EvidenceBundle.processing_run_id == run_id,
        )
        .values(**values)
        .returning(EvidenceBundle.id)
        .execution_options(synchronize_session=False)
    )
    if changed is None:
        raise EvidenceTransitionConflict
