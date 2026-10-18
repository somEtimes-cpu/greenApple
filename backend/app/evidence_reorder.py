"""Atomic ledger-scoped permutation without relaxing file order constraints."""

from uuid import UUID

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.evidence_contracts import EvidenceReorder, EvidenceReorderError
from app.evidence_reads import EvidenceBundleView, get_evidence_bundle_view_for_ledger
from app.evidence_service import EvidenceNotFound
from app.models import AuditEvent, EvidenceBundle, EvidenceFile, LedgerMembership


def reorder_evidence_files_for_ledger(
    *, session: Session, access: LedgerAccess, bundle_id: UUID, data: EvidenceReorder
) -> EvidenceBundleView:
    require_minimum_role(access=access, minimum_role="editor")
    with session.begin():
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
        bundle = session.scalar(
            select(EvidenceBundle)
            .where(
                EvidenceBundle.ledger_id == access.ledger_id,
                EvidenceBundle.id == bundle_id,
            )
            .with_for_update()
        )
        if bundle is None:
            raise EvidenceNotFound
        if bundle.status not in {"uploaded", "queued", "preprocessing"}:
            raise EvidenceReorderError("evidence_bundle_not_reorderable")
        rows = session.execute(
            select(EvidenceFile.id, EvidenceFile.file_order)
            .where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
            )
            .limit(len(data.file_ids) + 1)
        ).all()
        if (
            not data.file_ids
            or len(set(data.file_ids)) != len(data.file_ids)
            or len(rows) != len(data.file_ids)
            or {row.id for row in rows} != set(data.file_ids)
        ):
            raise EvidenceReorderError("validation_error")
        offset = max(row.file_order for row in rows) + 1
        if offset + len(rows) - 1 > 2147483647:
            raise EvidenceReorderError("validation_error")
        # Vacate all final positions before assigning any: uniqueness stays active.
        for base in (offset, 0):
            session.execute(
                update(EvidenceFile)
                .where(
                    EvidenceFile.ledger_id == access.ledger_id,
                    EvidenceFile.evidence_bundle_id == bundle_id,
                )
                .values(
                    file_order=case(
                        {
                            file_id: index + base
                            for index, file_id in enumerate(data.file_ids)
                        },
                        value=EvidenceFile.id,
                    ),
                    updated_at=func.now(),
                )
            )
        session.execute(
            update(EvidenceBundle)
            .where(
                EvidenceBundle.ledger_id == access.ledger_id,
                EvidenceBundle.id == bundle_id,
            )
            .values(updated_at=func.now())
        )
        session.add(
            AuditEvent(
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                event_type="evidence.reordered",
                resource_type="evidence_bundle",
                resource_id=bundle_id,
                metadata_json=None,
            )
        )
        session.flush()
        result = get_evidence_bundle_view_for_ledger(
            session=session, access=access, bundle_id=bundle_id
        )
    return result
