"""Authorized metadata reads within the caller's transaction; no storage I/O."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.models import EvidenceBundle, EvidenceFile


class EvidenceNotFound(Exception):
    """No evidence bundle exists in the authorized ledger."""


def get_evidence_bundle_for_ledger(
    *, session: Session, access: LedgerAccess, bundle_id: UUID
) -> EvidenceBundle:
    require_minimum_role(access=access, minimum_role="viewer")
    row = session.scalar(
        select(EvidenceBundle).where(
            EvidenceBundle.ledger_id == access.ledger_id,
            EvidenceBundle.id == bundle_id,
        )
    )
    if row is None:
        raise EvidenceNotFound
    return row


def list_evidence_files_for_bundle(
    *,
    session: Session,
    access: LedgerAccess,
    bundle_id: UUID,
    after_file_order: int = -1,
    limit: int = 100,
) -> list[EvidenceFile]:
    if type(after_file_order) is not int or after_file_order < -1:
        raise ValueError("Invalid evidence file position")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid evidence file page size")
    get_evidence_bundle_for_ledger(session=session, access=access, bundle_id=bundle_id)
    return list(
        session.scalars(
            select(EvidenceFile)
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
                EvidenceFile.file_order > after_file_order,
            )
            .order_by(EvidenceFile.file_order)
            .limit(limit)
        )
    )
