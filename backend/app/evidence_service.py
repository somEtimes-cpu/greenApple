"""Ledger-scoped evidence reads and atomic upload metadata/audit persistence."""

from uuid import UUID

import psycopg
from sqlalchemy import Connection, insert, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.evidence_contracts import (
    EvidenceCommitUnknown,
    EvidenceUploadMetadata,
    StoredEvidenceFile,
    UploadedEvidenceBundle,
)
from app.evidence_contracts import (
    EvidenceNotFound as EvidenceNotFound,
)
from app.evidence_state import INITIAL_STATUS
from app.models import AuditEvent, EvidenceBundle, EvidenceFile, LedgerMembership


def persist_uploaded_bundle(
    *,
    session: Session,
    access: LedgerAccess,
    bundle_id: UUID,
    metadata: EvidenceUploadMetadata,
    files: list[StoredEvidenceFile],
) -> bytes:
    """Own a short transaction after storage IO; publish only acknowledged commit."""
    require_minimum_role(access=access, minimum_role="editor")
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise ValueError("Evidence upload requires a clean inactive session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Evidence upload requires an inactive bound connection")
    body = (
        UploadedEvidenceBundle(id=bundle_id, files=[file.detail for file in files])
        .model_dump_json()
        .encode()
    )
    transaction = session.begin()
    try:
        connection = session.connection()
        driver = connection.connection.driver_connection
        if not isinstance(driver, psycopg.Connection) or driver.autocommit:
            raise ValueError("Evidence upload requires PostgreSQL transactions")
        connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        # Keep revocation/role changes serialized only for the final short commit.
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
        current = LedgerAccess.model_validate(
            {
                "user_id": access.user_id,
                "ledger_id": access.ledger_id,
                "role": role,
            }
        )
        require_minimum_role(access=current, minimum_role="editor")
        session.execute(
            insert(EvidenceBundle).values(
                id=bundle_id,
                ledger_id=access.ledger_id,
                created_by_user_id=access.user_id,
                status=INITIAL_STATUS,
                **metadata.model_dump(),
            )
        )
        session.execute(
            insert(EvidenceFile),
            [
                {
                    **file.detail.model_dump(),
                    "ledger_id": access.ledger_id,
                    "evidence_bundle_id": bundle_id,
                    "original_filename": file.original_filename,
                    "original_storage_key": file.key,
                }
                for file in files
            ],
        )
        session.execute(
            insert(AuditEvent).values(
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                event_type="evidence.uploaded",
                resource_type="evidence_bundle",
                resource_id=bundle_id,
                metadata_json=None,
            )
        )
    except BaseException:
        transaction.rollback()
        raise
    try:
        transaction.commit()
    except DBAPIError as error:
        state = getattr(error.orig, "sqlstate", None)
        if (
            not error.connection_invalidated
            and state is not None
            and (state.startswith("23") or state in {"40001", "40P01"})
        ):
            # Constraint/serialization/deadlock errors definitively reject commit.
            raise
        raise EvidenceCommitUnknown from None
    except BaseException:
        # A lost acknowledgement must not cause deletion of committed originals.
        raise EvidenceCommitUnknown from None
    return body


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
