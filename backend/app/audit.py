"""ID-only business audit insertion within the caller's resource transaction."""

from collections.abc import Sequence
from typing import Literal, get_args
from uuid import UUID, uuid4

from sqlalchemy import Connection, insert

from app.auth.ledger import LedgerAccess
from app.models import AuditEvent

AuditEventType = Literal[
    "ledger.transactions_exported",
    "transaction.created",
    "transaction.updated",
    "transaction.voided",
    "transaction.evidence_attached",
    "transaction.evidence_detached",
    "transaction.relation_created",
    "transaction.relation_deleted",
    "transaction.suggestion_dismissed",
    "reimbursement.created",
    "reimbursement.updated",
    "reimbursement.deleted",
    "reimbursement.status_changed",
    "reimbursement.expense_attached",
    "reimbursement.expense_detached",
    "reimbursement.payment_attached",
    "reimbursement.payment_detached",
    "reimbursement.recomputed",
]


def insert_resource_audit(
    *,
    connection: Connection,
    access: LedgerAccess,
    resource_id: UUID,
    event_type: AuditEventType,
    request_id: str,
) -> None:
    _check_event_type(event_type)
    connection.execute(
        insert(AuditEvent).values(**_row(access, resource_id, event_type, request_id))
    )


def insert_resource_audits(
    *,
    connection: Connection,
    access: LedgerAccess,
    resource_ids: Sequence[UUID],
    event_type: AuditEventType,
    request_id: str,
) -> None:
    _check_event_type(event_type)
    if not resource_ids:
        return
    connection.execute(
        insert(AuditEvent),
        [
            _row(access, resource_id, event_type, request_id)
            for resource_id in resource_ids
        ],
    )


def _check_event_type(event_type: str) -> None:
    if event_type not in get_args(AuditEventType):
        raise ValueError("Invalid business audit event")


def _row(
    access: LedgerAccess, resource_id: UUID, event_type: str, request_id: str
) -> dict[str, object]:
    return dict(
        id=uuid4(),
        ledger_id=access.ledger_id,
        user_id=access.user_id,
        event_type=event_type,
        resource_type="ledger"
        if event_type.startswith("ledger.")
        else "transaction"
        if event_type.startswith("transaction.")
        else "reimbursement_group",
        resource_id=resource_id,
        request_id=request_id,
        metadata_json=None,
    )
