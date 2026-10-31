"""Reimbursement invariants shared by claim writers and transaction edit/void."""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, bindparam, func, select, update

from app.audit import insert_resource_audits
from app.auth.ledger import LedgerAccess
from app.models import (
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
)
from app.reimbursements.contracts import InvalidReimbursement
from app.transactions.contracts import TransactionRelationsConflict

IN_FLIGHT = frozenset({"submitted", "partially_reimbursed", "reimbursed"})
MAX_MONEY = Decimal("999999999999999.9999")


def derived_status(status: str, paid: Decimal, target: Decimal | None) -> str:
    if status not in IN_FLIGHT or target is None:
        return status
    if paid >= target:
        return "reimbursed"
    return "partially_reimbursed" if paid > 0 else "submitted"


def checked_total(value: Decimal) -> Decimal:
    if not value.is_finite() or not 0 <= value <= MAX_MONEY:
        raise InvalidReimbursement
    return value


def expense_total(
    connection: Connection,
    access: LedgerAccess,
    group_id: UUID,
    *,
    eligible: bool = False,
) -> Decimal:
    query = (
        select(
            func.coalesce(
                func.sum(ReimbursementExpense.reimbursable_amount), Decimal(0)
            )
        )
        .join(
            Transaction,
            (Transaction.id == ReimbursementExpense.transaction_id)
            & (Transaction.ledger_id == ReimbursementExpense.ledger_id),
        )
        .where(
            ReimbursementExpense.ledger_id == access.ledger_id,
            ReimbursementExpense.reimbursement_group_id == group_id,
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == "confirmed",
        )
    )
    if eligible:
        query = query.where(
            ReimbursementExpense.claim_status.not_in(("personal", "rejected"))
        )
    result = connection.scalar(query)
    assert result is not None
    return result


def recompute_group(
    connection: Connection, access: LedgerAccess, group: RowMapping
) -> None:
    """Caller holds the group lock; no transaction locks are acquired here."""
    paid = connection.scalar(
        select(func.coalesce(func.sum(ReimbursementPayment.applied_amount), Decimal(0)))
        .join(
            Transaction,
            (Transaction.id == ReimbursementPayment.transaction_id)
            & (Transaction.ledger_id == ReimbursementPayment.ledger_id),
        )
        .where(
            ReimbursementPayment.ledger_id == access.ledger_id,
            ReimbursementPayment.reimbursement_group_id == group["id"],
            Transaction.ledger_id == access.ledger_id,
            Transaction.status == "confirmed",
        )
    )
    assert paid is not None
    checked_total(paid)
    target = (
        group["approved_amount"]
        if group["approved_amount"] is not None
        else group["submitted_amount"]
    )
    connection.execute(
        update(ReimbursementGroup)
        .where(
            ReimbursementGroup.ledger_id == access.ledger_id,
            ReimbursementGroup.id == group["id"],
        )
        .values(
            reimbursed_amount=paid,
            status=derived_status(group["status"], paid, target),
            updated_at=func.statement_timestamp(),
        )
    )


def check_transaction_edit(
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    changes: set[str],
) -> None:
    if not changes & {"amount", "direction", "currency"}:
        return
    for model in (ReimbursementExpense, ReimbursementPayment):
        if (
            connection.scalar(
                select(model.transaction_id)
                .where(
                    model.ledger_id == access.ledger_id,
                    model.transaction_id == transaction_id,
                )
                .limit(1)
            )
            is not None
        ):
            raise TransactionRelationsConflict


def recompute_for_void(
    connection: Connection, access: LedgerAccess, transaction_id: UUID
) -> None:
    """The void writer holds the transaction lock before acquiring sorted groups."""
    memberships = (
        select(ReimbursementExpense.reimbursement_group_id)
        .where(
            ReimbursementExpense.ledger_id == access.ledger_id,
            ReimbursementExpense.transaction_id == transaction_id,
        )
        .union(
            select(ReimbursementPayment.reimbursement_group_id).where(
                ReimbursementPayment.ledger_id == access.ledger_id,
                ReimbursementPayment.transaction_id == transaction_id,
            )
        )
    )
    cursor = None
    correlation = str(uuid4())
    while True:
        query = select(ReimbursementGroup).where(
            ReimbursementGroup.ledger_id == access.ledger_id,
            ReimbursementGroup.id.in_(memberships),
        )
        if cursor is not None:
            query = query.where(ReimbursementGroup.id > cursor)
        # The transaction lock freezes membership; page locks in global UUID order.
        groups = (
            connection.execute(
                query.order_by(ReimbursementGroup.id)
                .limit(100)
                .with_for_update(of=ReimbursementGroup)
            )
            .mappings()
            .all()
        )
        if not groups:
            return
        ids = [group["id"] for group in groups]
        totals = dict(
            connection.execute(
                select(
                    ReimbursementPayment.reimbursement_group_id,
                    func.sum(ReimbursementPayment.applied_amount),
                )
                .join(
                    Transaction,
                    (Transaction.id == ReimbursementPayment.transaction_id)
                    & (Transaction.ledger_id == ReimbursementPayment.ledger_id),
                )
                .where(
                    ReimbursementPayment.ledger_id == access.ledger_id,
                    ReimbursementPayment.reimbursement_group_id.in_(ids),
                    Transaction.ledger_id == access.ledger_id,
                    Transaction.status == "confirmed",
                )
                .group_by(ReimbursementPayment.reimbursement_group_id)
            )
            .tuples()
            .all()
        )
        changes = []
        for group in groups:
            paid = checked_total(totals.get(group["id"], Decimal(0)))
            target = (
                group["approved_amount"]
                if group["approved_amount"] is not None
                else group["submitted_amount"]
            )
            changes.append(
                dict(
                    group_key=group["id"],
                    paid_value=paid,
                    status_value=derived_status(group["status"], paid, target),
                )
            )
        connection.execute(
            update(ReimbursementGroup)
            .where(
                ReimbursementGroup.ledger_id == access.ledger_id,
                ReimbursementGroup.id == bindparam("group_key"),
            )
            .values(
                reimbursed_amount=bindparam("paid_value"),
                status=bindparam("status_value"),
                updated_at=func.statement_timestamp(),
            ),
            changes,
        )
        insert_resource_audits(
            connection=connection,
            access=access,
            resource_ids=ids,
            event_type="reimbursement.recomputed",
            request_id=correlation,
        )
        cursor = ids[-1]
