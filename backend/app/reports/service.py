"""Ledger-scoped NUMERIC aggregation in one read-only monthly snapshot."""

from decimal import Context, Decimal, localcontext
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import Connection, Numeric, and_, func, select, type_coerce
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.transaction import db_transaction
from app.models import Category, TransactionAllocation
from app.reports.contracts import (
    CategoryReport,
    CurrencyReport,
    MonthlyReport,
    ReportStateConflict,
    ReportUnavailable,
    format_report_money,
    month_bounds,
    parse_month,
)
from app.reports.queries import report_parents, validate_parents


def _aggregate(
    *, connection: Connection, parents: CTE, ledger_id: UUID, month: str
) -> MonthlyReport:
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
    return result


def get_monthly_report(
    *, access: LedgerAccess, session: Session, month: str
) -> MonthlyReport:
    require_minimum_role(access=access, minimum_role="viewer")
    valid = parse_month(month)
    first, last = month_bounds(valid)
    parents = report_parents(ledger_id=access.ledger_id, first=first, last=last)
    try:
        with db_transaction(
            session=session,
            isolation="REPEATABLE READ",
            read_only=True,
            unavailable=ReportUnavailable,
        ) as connection:
            validate_parents(
                connection=connection, parents=parents, ledger_id=access.ledger_id
            )
            result = _aggregate(
                connection=connection,
                parents=parents,
                ledger_id=access.ledger_id,
                month=valid,
            )
    except ValidationError:
        raise ReportStateConflict from None
    return result
