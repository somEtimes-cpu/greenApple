"""Scoped adjustment graph; group denominators precede the expense date filter."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Connection, Uuid, and_, cast, func, null, or_, select, union_all
from sqlalchemy.sql.selectable import CTE

from app.models import (
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
    TransactionAllocation,
    TransactionRelation,
)
from app.reports.contracts import ReportStateConflict
from app.reports.formulas import apportion


@dataclass(frozen=True)
class Attribution:
    adjustments: CTE
    allocation_shares: CTE
    groups: CTE
    contributors: CTE


def build_attribution(
    *, connection: Connection, ledger_id: UUID, originals: CTE
) -> Attribution:
    tx = Transaction.__table__.c
    relation = TransactionRelation.__table__.c
    expense = ReimbursementExpense.__table__.c
    payment = ReimbursementPayment.__table__.c
    group = ReimbursementGroup.__table__.c
    active = and_(
        tx.ledger_id == ledger_id,
        tx.status == "confirmed",
        tx.transaction_kind != "transfer",
    )
    refunds = (
        select(
            relation.id.label("relation_id"),
            relation.amount,
            originals.c.id.label("original_transaction_id"),
            originals.c.occurred_on.label("original_date"),
            originals.c.currency,
            originals.c.amount.label("original_amount"),
            tx.id.label("counterpart_transaction_id"),
            tx.occurred_on.label("counterpart_date"),
            tx.amount.label("source_amount"),
            tx.currency.label("source_currency"),
            tx.direction.label("source_direction"),
        )
        .select_from(originals)
        .join(
            TransactionRelation,
            and_(
                relation.ledger_id == ledger_id,
                relation.to_transaction_id == originals.c.id,
                relation.relation_type == "refund_of",
            ),
        )
        .join(Transaction, and_(tx.id == relation.from_transaction_id, active))
        .cte("refunds")
    )
    relevant_groups = (
        select(group.id, group.currency)
        .where(
            group.ledger_id == ledger_id,
            group.status != "cancelled",
            group.id.in_(
                select(expense.reimbursement_group_id)
                .join(originals, originals.c.id == expense.transaction_id)
                .where(expense.ledger_id == ledger_id)
            ),
        )
        .cte("relevant_groups")
    )
    expenses = (
        select(
            expense.reimbursement_group_id.label("group_id"),
            expense.transaction_id,
            expense.reimbursable_amount.label("weight"),
            tx.amount.label("transaction_amount"),
            tx.direction,
            tx.currency,
            relevant_groups.c.currency.label("group_currency"),
        )
        .join(
            relevant_groups,
            relevant_groups.c.id == expense.reimbursement_group_id,
        )
        .join(Transaction, and_(tx.id == expense.transaction_id, active))
        .where(
            expense.ledger_id == ledger_id,
            expense.claim_status.not_in(("personal", "rejected")),
        )
        .cte("eligible_expenses")
    )
    payments = (
        select(
            payment.reimbursement_group_id.label("group_id"),
            payment.transaction_id,
            payment.applied_amount,
            tx.occurred_on,
            tx.amount.label("transaction_amount"),
            tx.direction,
            tx.currency,
            relevant_groups.c.currency.label("group_currency"),
        )
        .join(relevant_groups, relevant_groups.c.id == payment.reimbursement_group_id)
        .join(Transaction, and_(tx.id == payment.transaction_id, active))
        .where(payment.ledger_id == ledger_id)
        .cte("active_payments")
    )
    _validate_links(connection, refunds, expenses, payments)
    weights = (
        select(expenses.c.group_id, func.sum(expenses.c.weight).label("weight"))
        .group_by(expenses.c.group_id)
        .cte("group_weights")
    )
    paid = (
        select(
            payments.c.group_id,
            func.sum(payments.c.applied_amount).label("paid"),
            func.max(payments.c.occurred_on).label("counterpart_date"),
        )
        .group_by(payments.c.group_id)
        .cte("group_payments")
    )
    total_weight = func.coalesce(weights.c.weight, Decimal(0))
    total_paid = func.coalesce(paid.c.paid, Decimal(0))
    groups = (
        select(
            relevant_groups.c.id,
            relevant_groups.c.currency,
            func.least(total_paid, total_weight).label("distributable"),
            (total_paid - func.least(total_paid, total_weight)).label("unattributed"),
            paid.c.counterpart_date,
        )
        .outerjoin(weights, weights.c.group_id == relevant_groups.c.id)
        .outerjoin(paid, paid.c.group_id == relevant_groups.c.id)
        .cte("report_groups")
    )
    weighted_expenses = (
        select(
            expenses.c.group_id,
            expenses.c.transaction_id,
            expenses.c.weight,
            groups.c.distributable.label("amount"),
            groups.c.counterpart_date,
        )
        .join(groups, groups.c.id == expenses.c.group_id)
        .where(expenses.c.weight > Decimal(0), groups.c.distributable > Decimal(0))
        .cte("weighted_expenses")
    )
    reimbursed = apportion(
        weighted_expenses,
        partition=("group_id",),
        key="transaction_id",
        name="reimbursed_expenses",
    )
    no_id = cast(null(), Uuid())
    adjustments = union_all(
        select(
            refunds.c.original_transaction_id,
            refunds.c.original_date,
            refunds.c.currency,
            refunds.c.amount,
            refunds.c.relation_id,
            no_id.label("group_id"),
            refunds.c.counterpart_transaction_id,
            refunds.c.counterpart_date,
        ),
        select(
            originals.c.id,
            originals.c.occurred_on,
            originals.c.currency,
            reimbursed.c.share,
            no_id,
            reimbursed.c.group_id,
            no_id,
            reimbursed.c.counterpart_date,
        )
        .join(originals, originals.c.id == reimbursed.c.transaction_id)
        .where(reimbursed.c.share > 0),
    ).cte("report_adjustments")
    allocation = TransactionAllocation.__table__.c
    weighted_allocations = (
        select(
            adjustments,
            allocation.id.label("allocation_id"),
            allocation.category_id,
            allocation.amount.label("weight"),
        )
        .join(
            TransactionAllocation,
            and_(
                allocation.ledger_id == ledger_id,
                allocation.transaction_id == adjustments.c.original_transaction_id,
            ),
        )
        .cte("weighted_allocations")
    )
    shares = apportion(
        weighted_allocations,
        partition=("relation_id", "group_id", "original_transaction_id"),
        key="allocation_id",
        name="allocation_shares",
    )
    contributor_ids = union_all(
        select(originals.c.id),
        select(refunds.c.counterpart_transaction_id),
        select(expenses.c.transaction_id),
        select(payments.c.transaction_id),
    )
    contributors = (
        select(
            tx.id,
            tx.ledger_id,
            tx.direction,
            tx.transaction_kind,
            tx.amount,
            tx.currency,
            tx.occurred_on,
        )
        .where(active, tx.id.in_(contributor_ids))
        .cte("report_contributors")
    )
    return Attribution(adjustments, shares, groups, contributors)


def _validate_links(
    connection: Connection, refunds: CTE, expenses: CTE, payments: CTE
) -> None:
    invalid_refund = select(1).where(
        or_(
            refunds.c.amount.is_(None),
            refunds.c.amount <= Decimal(0),
            refunds.c.amount > refunds.c.source_amount,
            refunds.c.currency != refunds.c.source_currency,
            refunds.c.source_direction != "inflow",
        )
    )
    excessive_refunds = (
        select(1)
        .select_from(refunds)
        .group_by(refunds.c.original_transaction_id, refunds.c.original_amount)
        .having(func.sum(refunds.c.amount) > refunds.c.original_amount)
    )
    invalid_expense = select(1).where(
        or_(
            expenses.c.weight > expenses.c.transaction_amount,
            expenses.c.direction != "outflow",
            expenses.c.currency != expenses.c.group_currency,
        )
    )
    invalid_payment = select(1).where(
        or_(
            payments.c.applied_amount > payments.c.transaction_amount,
            payments.c.direction != "inflow",
            payments.c.currency != payments.c.group_currency,
        )
    )
    if connection.scalar(
        select(
            or_(
                invalid_refund.exists(),
                excessive_refunds.exists(),
                invalid_expense.exists(),
                invalid_payment.exists(),
            )
        )
    ):
        raise ReportStateConflict
