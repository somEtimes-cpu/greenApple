"""Bound, ledger-scoped history predicates; child matches never multiply rows."""

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, or_, select, tuple_
from sqlalchemy.orm import aliased

from app.models import (
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionRelation,
)
from app.transactions.contracts import (
    TransactionListQuery,
    TransactionSummary,
    reference_ids,
)


def history_statement(*, ledger_id: UUID, query: TransactionListQuery) -> Select[Any]:
    statement = select(
        *(getattr(Transaction, name) for name in TransactionSummary.model_fields)
    ).where(Transaction.ledger_id == ledger_id)
    if query.date_from is not None:
        statement = statement.where(Transaction.occurred_on >= query.date_from)
    if query.date_to is not None:
        statement = statement.where(Transaction.occurred_on <= query.date_to)
    if query.direction is not None:
        statement = statement.where(Transaction.direction == query.direction)
    if query.kind is not None:
        statement = statement.where(Transaction.transaction_kind == query.kind)
    if query.status != "all":
        statement = statement.where(Transaction.status == query.status)
    if query.payment_method_id is not None:
        statement = statement.where(
            Transaction.payment_method_id.in_(reference_ids(query.payment_method_id))
        )
    if query.merchant_id is not None:
        statement = statement.where(
            Transaction.merchant_id.in_(reference_ids(query.merchant_id))
        )
    if query.merchant_q is not None:
        statement = statement.where(
            Transaction.merchant_display_name.icontains(
                query.merchant_q, autoescape=True
            )
        )
    if query.category_id is not None:
        statement = statement.where(
            select(TransactionAllocation.id)
            .where(
                TransactionAllocation.ledger_id == ledger_id,
                TransactionAllocation.transaction_id == Transaction.id,
                TransactionAllocation.category_id.in_(reference_ids(query.category_id)),
            )
            .exists()
        )
    if query.amount_min is not None:
        statement = statement.where(Transaction.amount >= Decimal(query.amount_min))
    if query.amount_max is not None:
        statement = statement.where(Transaction.amount <= Decimal(query.amount_max))
    if query.has_evidence is not None:
        evidence = (
            select(TransactionEvidence.transaction_id)
            .where(
                TransactionEvidence.ledger_id == ledger_id,
                TransactionEvidence.transaction_id == Transaction.id,
            )
            .exists()
        )
        statement = statement.where(evidence if query.has_evidence else ~evidence)
    if query.reimbursement is not None:
        memberships = []
        for link in (ReimbursementExpense, ReimbursementPayment):
            membership = (
                select(link.transaction_id)
                .join(
                    ReimbursementGroup,
                    (ReimbursementGroup.id == link.reimbursement_group_id)
                    & (ReimbursementGroup.ledger_id == link.ledger_id),
                )
                .where(
                    link.ledger_id == ledger_id,
                    link.transaction_id == Transaction.id,
                    ReimbursementGroup.ledger_id == ledger_id,
                )
            )
            if query.reimbursement.startswith("group:"):
                membership = membership.where(
                    ReimbursementGroup.id == UUID(query.reimbursement[6:])
                )
            elif query.reimbursement.startswith("status:"):
                membership = membership.where(
                    ReimbursementGroup.status == query.reimbursement[7:]
                )
            memberships.append(membership.exists())
        reimbursed = or_(*memberships)
        statement = statement.where(
            ~reimbursed if query.reimbursement == "none" else reimbursed
        )
    if query.refund_linked is not None:
        source, target = aliased(Transaction), aliased(Transaction)
        refund = (
            select(TransactionRelation.id)
            .join(
                source,
                (source.id == TransactionRelation.from_transaction_id)
                & (source.ledger_id == TransactionRelation.ledger_id),
            )
            .join(
                target,
                (target.id == TransactionRelation.to_transaction_id)
                & (target.ledger_id == TransactionRelation.ledger_id),
            )
            .where(
                TransactionRelation.ledger_id == ledger_id,
                TransactionRelation.relation_type == "refund_of",
                source.ledger_id == ledger_id,
                target.ledger_id == ledger_id,
                source.status == "confirmed",
                target.status == "confirmed",
                or_(
                    TransactionRelation.from_transaction_id == Transaction.id,
                    TransactionRelation.to_transaction_id == Transaction.id,
                ),
            )
            .exists()
        )
        statement = statement.where(refund if query.refund_linked else ~refund)
    if query.cursor is not None:
        statement = statement.where(
            tuple_(Transaction.occurred_on, Transaction.id)
            < (query.cursor.occurred_on, query.cursor.id)
        )
    return statement.order_by(
        Transaction.occurred_on.desc(), Transaction.id.desc()
    ).limit(query.limit + 1)
