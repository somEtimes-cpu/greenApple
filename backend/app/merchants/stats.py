"""Ledger-scoped merchant profiles computed from current transaction allocations."""

from calendar import monthrange
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, RowMapping, case, func, select

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.categories.defaults import SYSTEM_FALLBACK
from app.models import (
    Category,
    Ledger,
    Merchant,
    Transaction,
    TransactionAllocation,
)

# Calendar months, inclusive younger edges; future observations use RECENT_WEIGHT.
RECENT_MONTHS, MIDDLE_MONTHS = 3, 12
RECENT_WEIGHT, MIDDLE_WEIGHT, OLD_WEIGHT = map(Decimal, ("1.0", "0.5", "0.25"))
SCORE_QUANTUM = Decimal("0.00000001")


class MerchantNotFound(Exception):
    """No merchant in the authorized ledger matches the supplied ID."""


class MerchantCategoryProfile(NamedTuple):
    category_id: UUID
    transaction_count: int
    allocated_amount: Decimal
    weighted_score: Decimal
    share: Decimal


def _months_before(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def _local_date(as_of: date, timezone: str) -> date:
    if isinstance(as_of, datetime):
        if as_of.utcoffset() is None:
            raise ValueError("as_of datetime must be timezone-aware")
        return as_of.astimezone(ZoneInfo(timezone)).date()
    if type(as_of) is not date:
        raise ValueError("as_of must be a ledger-local date or aware datetime")
    return as_of


def _timezone(connection: Connection, ledger_id: UUID, merchant_id: UUID) -> str:
    timezone = connection.scalar(
        select(Ledger.timezone)
        .join(Merchant, Merchant.ledger_id == Ledger.id)
        .where(Merchant.ledger_id == ledger_id, Merchant.id == merchant_id)
    )
    if timezone is None:
        raise MerchantNotFound
    return timezone


def _category_totals(
    connection: Connection,
    ledger_id: UUID,
    merchant_id: UUID,
    as_of: date,
    limit: int | None,
) -> list[RowMapping]:
    weight = case(
        (
            Transaction.occurred_on >= _months_before(as_of, RECENT_MONTHS),
            RECENT_WEIGHT,
        ),
        (
            Transaction.occurred_on >= _months_before(as_of, MIDDLE_MONTHS),
            MIDDLE_WEIGHT,
        ),
        else_=OLD_WEIGHT,
    )
    # The allocation unique key permits at most one row per transaction/category.
    return list(
        connection.execute(
            select(
                TransactionAllocation.category_id,
                func.count().label("transaction_count"),
                func.sum(TransactionAllocation.amount).label("allocated_amount"),
                func.sum(weight).label("weighted_score"),
                func.sum(func.sum(weight)).over().label("total_weight"),
            )
            .select_from(Transaction)
            .join(
                TransactionAllocation,
                (TransactionAllocation.ledger_id == Transaction.ledger_id)
                & (TransactionAllocation.transaction_id == Transaction.id),
            )
            .join(
                Category,
                (Category.ledger_id == TransactionAllocation.ledger_id)
                & (Category.id == TransactionAllocation.category_id),
            )
            .where(
                Transaction.ledger_id == ledger_id,
                Transaction.merchant_id == merchant_id,
                Transaction.status == "confirmed",
                Transaction.transaction_kind != "transfer",
                ~(
                    Category.is_system
                    & (func.lower(Category.name) == SYSTEM_FALLBACK[0].lower())
                ),
            )
            .group_by(TransactionAllocation.category_id)
            .order_by(func.sum(weight).desc(), TransactionAllocation.category_id)
            .limit(limit)
        ).mappings()
    )


def merchant_category_profile(
    access: LedgerAccess,
    merchant_id: UUID,
    as_of: date,
    *,
    connection: Connection,
    limit: int | None = None,
) -> list[MerchantCategoryProfile]:
    """Read in caller's transaction; access must come from membership authorization.

    Aggregate one merchant at the explicit ledger-local date (or aware datetime).
    Shares use 38-digit Decimal arithmetic, eight places, HALF_EVEN rounding.
    """
    require_minimum_role(access=access, minimum_role="viewer")
    if limit is not None and not 1 <= limit <= 500:
        raise ValueError("Invalid profile limit")
    timezone = _timezone(connection, access.ledger_id, merchant_id)
    rows = _category_totals(
        connection, access.ledger_id, merchant_id, _local_date(as_of, timezone), limit
    )
    with localcontext(Context(prec=38, rounding=ROUND_HALF_EVEN)):
        total = rows[0]["total_weight"] if rows else Decimal(0)
        return [
            MerchantCategoryProfile(
                row["category_id"],
                row["transaction_count"],
                row["allocated_amount"],
                row["weighted_score"].quantize(SCORE_QUANTUM),
                (row["weighted_score"] / total).quantize(SCORE_QUANTUM),
            )
            for row in rows
        ]
