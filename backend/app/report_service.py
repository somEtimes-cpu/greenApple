"""Ledger-scoped NUMERIC aggregation in one read-only monthly snapshot."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Context, Decimal, localcontext
from uuid import UUID

import psycopg
from pydantic import ValidationError
from sqlalchemy import Connection, Numeric, and_, func, or_, select, type_coerce
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.categories import SYSTEM_FALLBACK
from app.db.errors import database_unavailable
from app.models import Category, Transaction, TransactionAllocation
from app.report_contracts import (
    CategoryReport,
    CurrencyReport,
    MonthlyReport,
    ReportStateConflict,
    ReportUnavailable,
    format_report_money,
    month_bounds,
    parse_month,
)

_PARENT_MAX = Decimal("999999999999999.9999")


@contextmanager
def _report_transaction(*, session: Session) -> Iterator[Connection]:
    if (
        not session.is_active
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise ValueError("Report requires an inactive, clean session")
    bind = session.get_bind()
    if isinstance(bind, Connection) and bind.in_transaction():
        raise ValueError("Report requires an inactive bound connection")
    acquiring = False
    try:
        with session.begin():
            acquiring = True
            connection = session.connection()
            acquiring = False
            driver = connection.connection.driver_connection
            if (
                connection.dialect.name != "postgresql"
                or connection.dialect.driver != "psycopg"
                or not isinstance(driver, psycopg.Connection)
                or driver.autocommit
            ):
                raise ValueError("Report requires PostgreSQL transactions")
            connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            yield connection
    except TimeoutError:
        if acquiring:
            raise ReportUnavailable from None
        raise
    except DBAPIError as error:
        if database_unavailable(error, during_acquisition=acquiring):
            raise ReportUnavailable from None
        raise


def _parents(*, ledger_id: UUID, first: date, last: date) -> CTE:
    return (
        select(
            Transaction.id,
            Transaction.ledger_id,
            Transaction.direction,
            Transaction.transaction_kind,
            Transaction.amount,
            Transaction.currency,
        )
        .where(
            Transaction.ledger_id == ledger_id,
            Transaction.status == "confirmed",
            or_(
                Transaction.transaction_kind != "transfer",
                Transaction.transaction_kind.is_(None),
            ),
            Transaction.occurred_on >= first,
            Transaction.occurred_on <= last,
        )
        .cte("report_parents")
    )


def _validate_parents(
    *, connection: Connection, parents: CTE, ledger_id: UUID
) -> None:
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
            parent.transaction_kind == "adjustment",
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


def _aggregate(
    *, connection: Connection, parents: CTE, ledger_id: UUID, month: str
) -> bytes:
    parent = parents.c
    parent_groups = connection.execute(
        select(
            parent.currency,
            func.count().label("transaction_count"),
            type_coerce(
                func.coalesce(
                    func.sum(parent.amount).filter(parent.direction == "inflow"),
                    Decimal(0),
                ),
                Numeric(),
            ).label("inflows"),
            type_coerce(
                func.coalesce(
                    func.sum(parent.amount).filter(parent.direction == "outflow"),
                    Decimal(0),
                ),
                Numeric(),
            ).label("outflows"),
        )
        .where(parent.ledger_id == ledger_id)
        .group_by(parent.currency)
        .order_by(parent.currency)
    ).mappings()
    # Detach these groups before the next statement, never materialize parents.
    currencies = list(parent_groups)
    child = TransactionAllocation.__table__.c
    category = Category.__table__.c
    category_groups = connection.execute(
        select(
            parent.currency,
            category.id,
            category.name,
            category.direction_scope,
            category.is_active,
            category.is_system,
            type_coerce(
                func.coalesce(
                    func.sum(child.amount).filter(parent.direction == "inflow"),
                    Decimal(0),
                ),
                Numeric(),
            ).label("inflows"),
            type_coerce(
                func.coalesce(
                    func.sum(child.amount).filter(parent.direction == "outflow"),
                    Decimal(0),
                ),
                Numeric(),
            ).label("outflows"),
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
        .join(
            Category,
            and_(category.ledger_id == ledger_id, category.id == child.category_id),
        )
        .where(parent.ledger_id == ledger_id)
        .group_by(
            parent.currency,
            category.id,
            category.name,
            category.direction_scope,
            category.is_active,
            category.is_system,
        )
        .order_by(parent.currency, category.id)
    ).mappings()
    by_currency: dict[str, list[CategoryReport]] = {}
    with localcontext(Context(prec=38)):
        for row in category_groups:
            by_currency.setdefault(row["currency"], []).append(
                CategoryReport(
                    category_id=str(row["id"]),
                    name=row["name"],
                    direction_scope=row["direction_scope"],
                    is_active=row["is_active"],
                    is_unclassified=row["is_system"],
                    inflows=format_report_money(row["inflows"]),
                    outflows=format_report_money(row["outflows"]),
                    net=format_report_money(
                        row["inflows"] - row["outflows"], signed=True
                    ),
                )
            )
        result = MonthlyReport(
            month=month,
            transaction_count=str(sum(row["transaction_count"] for row in currencies)),
            currencies=[
                CurrencyReport(
                    currency=row["currency"],
                    transaction_count=str(row["transaction_count"]),
                    inflows=format_report_money(row["inflows"]),
                    outflows=format_report_money(row["outflows"]),
                    net=format_report_money(
                        row["inflows"] - row["outflows"], signed=True
                    ),
                    categories=by_currency.get(row["currency"], []),
                )
                for row in currencies
            ],
        )
    return result.model_dump_json().encode("utf-8")


def get_monthly_report(*, access: LedgerAccess, session: Session, month: str) -> bytes:
    require_minimum_role(access=access, minimum_role="viewer")
    valid = parse_month(month)
    first, last = month_bounds(valid)
    parents = _parents(ledger_id=access.ledger_id, first=first, last=last)
    try:
        with _report_transaction(session=session) as connection:
            _validate_parents(
                connection=connection, parents=parents, ledger_id=access.ledger_id
            )
            body = _aggregate(
                connection=connection,
                parents=parents,
                ledger_id=access.ledger_id,
                month=valid,
            )
    except ValidationError:
        raise ReportStateConflict from None
    return body
