"""Shared scoped parents and stored-allocation validation for report readers."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Connection, and_, func, literal, or_, select
from sqlalchemy.sql.selectable import CTE

from app.categories.defaults import SYSTEM_FALLBACK
from app.models import Category, Transaction, TransactionAllocation
from app.reports.contracts import ReportStateConflict

_PARENT_MAX = Decimal("999999999999999.9999")


def report_parents(
    *, ledger_id: UUID, first: date, last: date, include_transfers: bool = False
) -> CTE:
    return (
        select(
            Transaction.id,
            Transaction.ledger_id,
            Transaction.direction,
            Transaction.transaction_kind,
            Transaction.amount,
            Transaction.currency,
            Transaction.occurred_on,
        )
        .where(
            Transaction.ledger_id == ledger_id,
            Transaction.status == "confirmed",
            or_(
                literal(include_transfers),
                Transaction.transaction_kind != "transfer",
                Transaction.transaction_kind.is_(None),
            ),
            Transaction.occurred_on >= first,
            Transaction.occurred_on <= last,
        )
        .cte("report_parents")
    )


def validate_parents(*, connection: Connection, parents: CTE, ledger_id: UUID) -> None:
    child = TransactionAllocation.__table__.c
    category = Category.__table__.c
    parent = parents.c
    fallback_name, fallback_scope, fallback_system, _ = SYSTEM_FALLBACK
    fallback_reference = or_(
        category.is_system.is_(True),
        func.lower(category.name) == fallback_name.lower(),
        child.source == "default_unclassified",
    )
    fallback_compatible = and_(
        func.lower(category.name) == fallback_name.lower(),
        category.direction_scope == fallback_scope,
        category.is_system.is_(fallback_system),
        category.is_active.is_(True),
    )
    invalid_child = or_(
        child.amount.is_(None),
        child.amount <= Decimal(0),
        child.amount > _PARENT_MAX,
        child.source.not_in(
            ("user", "model", "learned_rule", "item_rollup", "default_unclassified")
        ),
        child.source.is_(None),
        child.confidence < 0,
        child.confidence > 1,
        child.user_confirmed.is_(None),
        category.id.is_(None),
        category.name.is_(None),
        func.length(category.name) < 1,
        func.length(category.name) > 100,
        category.direction_scope.is_(None),
        category.direction_scope.not_in(("inflow", "outflow", "both")),
        and_(
            category.direction_scope != "both",
            category.direction_scope != parent.direction,
        ),
        category.is_active.is_(None),
        category.is_system.is_(None),
        and_(fallback_reference, ~fallback_compatible),
    )
    allocations = (
        select(
            child.ledger_id,
            child.transaction_id,
            func.count(child.id).label("allocation_count"),
            func.sum(child.amount).label("allocated"),
            func.bool_or(invalid_child).label("invalid"),
        )
        .select_from(parents)
        .join(
            TransactionAllocation,
            and_(
                child.ledger_id == ledger_id,
                child.ledger_id == parent.ledger_id,
                child.transaction_id == parent.id,
            ),
        )
        .outerjoin(
            Category,
            and_(category.ledger_id == ledger_id, category.id == child.category_id),
        )
        .where(parent.ledger_id == ledger_id)
        .group_by(child.ledger_id, child.transaction_id)
        .subquery("report_allocations")
    )
    valid_direction_kind = or_(
        and_(parent.transaction_kind == "purchase", parent.direction == "outflow"),
        and_(
            parent.transaction_kind.in_(("income", "refund", "reimbursement")),
            parent.direction == "inflow",
        ),
        and_(
            parent.transaction_kind.in_(("adjustment", "transfer")),
            parent.direction.in_(("inflow", "outflow")),
        ),
    )
    invalid = (
        select(1)
        .select_from(parents)
        .outerjoin(
            allocations,
            and_(
                allocations.c.ledger_id == ledger_id,
                allocations.c.transaction_id == parent.id,
            ),
        )
        .where(
            parent.ledger_id == ledger_id,
            or_(
                parent.direction.is_(None),
                parent.transaction_kind.is_(None),
                ~valid_direction_kind,
                parent.amount.is_(None),
                parent.amount < Decimal(0),
                parent.amount > _PARENT_MAX,
                parent.currency.is_(None),
                ~parent.currency.regexp_match(r"^[A-Z]{3}$"),
                allocations.c.invalid.is_(True),
                func.coalesce(allocations.c.allocated, Decimal(0)) != parent.amount,
                and_(
                    parent.amount == Decimal(0),
                    func.coalesce(allocations.c.allocation_count, 0) != 0,
                ),
            ),
        )
        .exists()
    )
    if connection.scalar(select(invalid)):
        raise ReportStateConflict
