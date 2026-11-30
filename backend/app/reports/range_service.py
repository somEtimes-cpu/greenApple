"""Two report views over the same authorized, read-only financial snapshot."""

from datetime import date, datetime, timedelta
from decimal import Context, Decimal, localcontext
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError
from sqlalchemy import Connection, Numeric, and_, func, select, type_coerce
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import CTE

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.transaction import db_transaction
from app.models import Category, Ledger, Merchant, Transaction, TransactionAllocation
from app.reports.attribution import Attribution, build_attribution
from app.reports.contracts import (
    ReportStateConflict,
    ReportUnavailable,
    format_report_money,
    month_bounds,
)
from app.reports.queries import report_parents, validate_parents
from app.reports.range_contracts import (
    ADJUSTMENT_LIMIT,
    GLANCE_CATEGORY_LIMIT,
    MERCHANT_LIMIT,
    CashCurrency,
    CashFlowReport,
    CashMonth,
    CashTotals,
    GlanceCategory,
    GlanceCurrency,
    GlanceMonth,
    GlanceReport,
    GlanceSpending,
    MerchantCurrency,
    MerchantSpendingReport,
    PersonalSpendingReport,
    SpendingAdjustment,
    SpendingCategory,
    SpendingCurrency,
    SpendingMerchant,
    SpendingTotals,
    report_range,
)


def _cash_totals(values: dict[str, Decimal]) -> CashTotals:
    return CashTotals(
        **{key: format_report_money(value) for key, value in values.items()},
        net=format_report_money(values["inflows"] - values["outflows"], signed=True),
    )


def get_cash_flow_report(
    *, access: LedgerAccess, session: Session, date_from: date, date_to: date
) -> CashFlowReport:
    require_minimum_role(access=access, minimum_role="viewer")
    first, last = report_range(date_from, date_to)
    parents = report_parents(
        ledger_id=access.ledger_id, first=first, last=last, include_transfers=True
    )
    p = parents.c
    sums = {
        "inflows": and_(p.direction == "inflow", p.transaction_kind != "transfer"),
        "outflows": and_(p.direction == "outflow", p.transaction_kind != "transfer"),
        "transfers_in": and_(p.direction == "inflow", p.transaction_kind == "transfer"),
        "transfers_out": and_(
            p.direction == "outflow", p.transaction_kind == "transfer"
        ),
    }
    month = func.to_char(p.occurred_on, "YYYY-MM")
    try:
        with (
            db_transaction(
                session=session,
                isolation="REPEATABLE READ",
                read_only=True,
                unavailable=ReportUnavailable,
            ) as connection,
            localcontext(Context(prec=38)),
        ):
            validate_parents(
                connection=connection, parents=parents, ledger_id=access.ledger_id
            )
            rows = connection.execute(
                select(
                    p.currency,
                    month.label("month"),
                    *(
                        type_coerce(
                            func.coalesce(
                                func.sum(p.amount).filter(condition), Decimal(0)
                            ),
                            Numeric(),
                        ).label(key)
                        for key, condition in sums.items()
                    ),
                )
                .group_by(p.currency, month)
                .order_by(p.currency, month)
            ).mappings()
            currencies: dict[str, dict[str, dict[str, Decimal]]] = {}
            for row in rows:
                currencies.setdefault(row["currency"], {})[row["month"]] = {
                    key: row[key] for key in sums
                }
            months = [
                f"{index // 12:04d}-{index % 12 + 1:02d}"
                for index in range(
                    first.year * 12 + first.month - 1, last.year * 12 + last.month
                )
            ]
            cash_currencies = []
            for currency, series in currencies.items():
                totals = {
                    key: sum((values[key] for values in series.values()), Decimal(0))
                    for key in sums
                }
                cash_months = [
                    CashMonth(
                        month=month,
                        **_cash_totals(
                            series.get(month, dict.fromkeys(sums, Decimal(0)))
                        ).model_dump(),
                    )
                    for month in months
                ]
                cash_currencies.append(
                    CashCurrency(
                        currency=currency,
                        **_cash_totals(totals).model_dump(),
                        months=cash_months,
                    )
                )
            result = CashFlowReport(
                date_from=first,
                date_to=last,
                currencies=cash_currencies,
            )
    except ValidationError:
        raise ReportStateConflict from None
    return result


def _spending_totals(
    gross: Decimal, refunds: Decimal, reimbursements: Decimal
) -> SpendingTotals:
    net = gross - refunds - reimbursements
    return SpendingTotals(
        gross=format_report_money(gross),
        refunds=format_report_money(refunds),
        reimbursements=format_report_money(reimbursements),
        net=format_report_money(net, signed=True),
        over_adjusted=net < 0,
    )


def _spending_currencies(
    connection: Connection, ledger_id: UUID, originals: CTE, attribution: Attribution
) -> list[SpendingCurrency]:
    allocation = TransactionAllocation.__table__.c
    category = Category.__table__.c
    gross = (
        select(
            originals.c.currency,
            allocation.category_id,
            type_coerce(func.sum(allocation.amount), Numeric()).label("gross"),
        )
        .join(
            TransactionAllocation,
            and_(
                allocation.ledger_id == ledger_id,
                allocation.transaction_id == originals.c.id,
            ),
        )
        .group_by(originals.c.currency, allocation.category_id)
        .cte("category_gross")
    )
    shares = attribution.allocation_shares.c
    credits = (
        select(
            shares.currency,
            shares.category_id,
            func.coalesce(
                func.sum(shares.share).filter(shares.relation_id.is_not(None)),
                Decimal(0),
            ).label("refunds"),
            func.coalesce(
                func.sum(shares.share).filter(shares.group_id.is_not(None)), Decimal(0)
            ).label("reimbursements"),
        )
        .group_by(shares.currency, shares.category_id)
        .cte("category_credits")
    )
    rows = connection.execute(
        select(
            gross,
            category.name,
            category.is_system,
            func.coalesce(credits.c.refunds, Decimal(0)).label("refunds"),
            func.coalesce(credits.c.reimbursements, Decimal(0)).label("reimbursements"),
        )
        .join(
            Category,
            and_(category.ledger_id == ledger_id, category.id == gross.c.category_id),
        )
        .outerjoin(
            credits,
            and_(
                credits.c.currency == gross.c.currency,
                credits.c.category_id == gross.c.category_id,
            ),
        )
        .order_by(gross.c.currency, gross.c.category_id)
    ).mappings()
    categories: dict[str, list[SpendingCategory]] = {}
    totals: dict[str, list[Decimal]] = {}
    for row in rows:
        values = [row["gross"], row["refunds"], row["reimbursements"]]
        categories.setdefault(row["currency"], []).append(
            SpendingCategory(
                category_id=str(row["category_id"]),
                name=row["name"],
                is_unclassified=row["is_system"],
                **_spending_totals(*values).model_dump(),
            )
        )
        prior = totals.setdefault(row["currency"], [Decimal(0)] * 3)
        totals[row["currency"]] = [a + b for a, b in zip(prior, values, strict=True)]
    group = attribution.groups.c
    unattributed = dict(
        connection.execute(
            select(
                group.currency, type_coerce(func.sum(group.unattributed), Numeric())
            ).group_by(group.currency)
        )
        .tuples()
        .all()
    )
    result = []
    for currency in sorted(totals.keys() | unattributed.keys()):
        summary = _spending_totals(*totals.get(currency, [Decimal(0)] * 3))
        lines = categories.get(currency, [])
        result.append(
            SpendingCurrency(
                currency=currency,
                **summary.model_dump(exclude={"over_adjusted"}),
                over_adjusted=summary.over_adjusted
                or any(line.over_adjusted for line in lines),
                unattributed_reimbursement=format_report_money(
                    unattributed.get(currency, Decimal(0))
                ),
                categories=lines,
            )
        )
    return result


def get_personal_spending_report(
    *, access: LedgerAccess, session: Session, date_from: date, date_to: date
) -> PersonalSpendingReport:
    require_minimum_role(access=access, minimum_role="viewer")
    first, last = report_range(date_from, date_to)
    parents = report_parents(ledger_id=access.ledger_id, first=first, last=last)
    originals = select(parents).where(parents.c.direction == "outflow").cte("originals")
    try:
        with (
            db_transaction(
                session=session,
                isolation="REPEATABLE READ",
                read_only=True,
                unavailable=ReportUnavailable,
            ) as connection,
            localcontext(Context(prec=38)),
        ):
            attribution = build_attribution(
                connection=connection, ledger_id=access.ledger_id, originals=originals
            )
            validate_parents(
                connection=connection,
                parents=attribution.contributors,
                ledger_id=access.ledger_id,
            )
            currencies = _spending_currencies(
                connection, access.ledger_id, originals, attribution
            )
            adjustments = attribution.adjustments
            rows = (
                connection.execute(
                    select(adjustments)
                    .order_by(
                        adjustments.c.original_date,
                        adjustments.c.original_transaction_id,
                        adjustments.c.relation_id,
                        adjustments.c.group_id,
                    )
                    .limit(ADJUSTMENT_LIMIT + 1)
                )
                .mappings()
                .all()
            )
            result = PersonalSpendingReport(
                date_from=first,
                date_to=last,
                currencies=currencies,
                adjustments=[
                    SpendingAdjustment.model_validate(
                        {
                            **row,
                            "amount": format_report_money(row["amount"]),
                            **{
                                key: None if row[key] is None else str(row[key])
                                for key in (
                                    "original_transaction_id",
                                    "relation_id",
                                    "group_id",
                                    "counterpart_transaction_id",
                                )
                            },
                        }
                    )
                    for row in rows[:ADJUSTMENT_LIMIT]
                ],
                truncated=len(rows) > ADJUSTMENT_LIMIT,
            )
    except ValidationError:
        raise ReportStateConflict from None
    return result


def get_merchant_spending_report(
    *, access: LedgerAccess, session: Session, date_from: date, date_to: date
) -> MerchantSpendingReport:
    require_minimum_role(access=access, minimum_role="viewer")
    first, last = report_range(date_from, date_to)
    parents = report_parents(ledger_id=access.ledger_id, first=first, last=last)
    originals = select(parents).where(parents.c.direction == "outflow").cte("originals")
    try:
        with (
            db_transaction(
                session=session,
                isolation="REPEATABLE READ",
                read_only=True,
                unavailable=ReportUnavailable,
            ) as connection,
            localcontext(Context(prec=38)),
        ):
            attribution = build_attribution(
                connection=connection, ledger_id=access.ledger_id, originals=originals
            )
            validate_parents(
                connection=connection,
                parents=attribution.contributors,
                ledger_id=access.ledger_id,
            )
            # Aggregate each original's credits before joining, avoiding fan-out.
            a = attribution.adjustments.c
            credits = (
                select(
                    a.original_transaction_id,
                    func.coalesce(
                        func.sum(a.amount).filter(a.relation_id.is_not(None)),
                        Decimal(0),
                    ).label("refunds"),
                    func.coalesce(
                        func.sum(a.amount).filter(a.group_id.is_not(None)), Decimal(0)
                    ).label("reimbursements"),
                )
                .group_by(a.original_transaction_id)
                .cte("merchant_credits")
            )
            name = func.coalesce(
                Merchant.canonical_name,
                Transaction.merchant_display_name,
                "Unknown merchant",
            )
            gross = func.sum(originals.c.amount)
            refunds = func.sum(func.coalesce(credits.c.refunds, Decimal(0)))
            reimbursed = func.sum(func.coalesce(credits.c.reimbursements, Decimal(0)))
            totals = (
                select(
                    originals.c.currency,
                    Transaction.merchant_id,
                    name.label("name"),
                    gross.label("gross"),
                    refunds.label("refunds"),
                    reimbursed.label("reimbursements"),
                    (gross - refunds - reimbursed).label("net"),
                )
                .join(
                    Transaction,
                    and_(
                        Transaction.ledger_id == access.ledger_id,
                        Transaction.id == originals.c.id,
                    ),
                )
                .outerjoin(
                    Merchant,
                    and_(
                        Merchant.ledger_id == access.ledger_id,
                        Merchant.id == Transaction.merchant_id,
                    ),
                )
                .outerjoin(credits, credits.c.original_transaction_id == originals.c.id)
                .group_by(originals.c.currency, Transaction.merchant_id, name)
                .cte("merchant_totals")
            )
            ranked = select(
                totals,
                func.row_number()
                .over(
                    partition_by=totals.c.currency,
                    order_by=(totals.c.net.desc(), totals.c.name, totals.c.merchant_id),
                )
                .label("rank"),
            ).cte("ranked_merchants")
            rows = connection.execute(
                select(ranked)
                .where(ranked.c.rank <= MERCHANT_LIMIT + 1)
                .order_by(ranked.c.currency, ranked.c.rank)
            ).mappings()
            currencies: dict[str, MerchantCurrency] = {}
            for row in rows:
                currency = currencies.setdefault(
                    row["currency"],
                    MerchantCurrency(
                        currency=row["currency"], merchants=[], truncated=False
                    ),
                )
                if row["rank"] > MERCHANT_LIMIT:
                    currencies[row["currency"]] = currency.model_copy(
                        update={"truncated": True}
                    )
                else:
                    currency.merchants.append(
                        SpendingMerchant(
                            merchant_id=str(row["merchant_id"])
                            if row["merchant_id"]
                            else None,
                            name=row["name"],
                            **_spending_totals(
                                row["gross"], row["refunds"], row["reimbursements"]
                            ).model_dump(),
                        )
                    )
            result = MerchantSpendingReport(
                date_from=first, date_to=last, currencies=list(currencies.values())
            )
    except ValidationError:
        raise ReportStateConflict from None
    return result


def _month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def _glance_categories(
    *,
    connection: Connection,
    parents: CTE,
    ledger_id: UUID,
    first: date,
    last: date,
) -> dict[str, list[GlanceCategory]]:
    """The largest outflow categories per currency between two dates, inclusive."""
    p = parents.c
    allocation = TransactionAllocation.__table__.c
    category = Category.__table__.c
    spent = func.sum(allocation.amount)
    ranked = (
        select(
            p.currency,
            category.id,
            category.name,
            category.is_system,
            type_coerce(spent, Numeric()).label("outflows"),
            func.row_number()
            .over(
                partition_by=p.currency,
                order_by=(spent.desc(), category.name, category.id),
            )
            .label("rank"),
        )
        .select_from(parents)
        .join(
            TransactionAllocation,
            and_(
                allocation.ledger_id == ledger_id,
                allocation.transaction_id == p.id,
            ),
        )
        .join(
            Category,
            and_(
                category.ledger_id == ledger_id,
                category.id == allocation.category_id,
            ),
        )
        .where(p.direction == "outflow", p.occurred_on.between(first, last))
        .group_by(p.currency, category.id, category.name, category.is_system)
        .subquery("glance_categories")
    )
    categories: dict[str, list[GlanceCategory]] = {}
    for row in connection.execute(
        select(ranked)
        .where(ranked.c.rank <= GLANCE_CATEGORY_LIMIT)
        .order_by(ranked.c.currency, ranked.c.rank)
    ).mappings():
        categories.setdefault(row["currency"], []).append(
            GlanceCategory(
                category_id=str(row["id"]),
                name=row["name"],
                is_unclassified=row["is_system"],
                outflows=format_report_money(row["outflows"]),
            )
        )
    return categories


def get_glance_report(
    *, access: LedgerAccess, session: Session, now: datetime
) -> GlanceReport:
    """Money out today, this week and this month in one snapshot, without transfers."""
    require_minimum_role(access=access, minimum_role="viewer")
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    try:
        with (
            db_transaction(
                session=session,
                isolation="REPEATABLE READ",
                read_only=True,
                unavailable=ReportUnavailable,
            ) as connection,
            localcontext(Context(prec=38)),
        ):
            ledger = connection.execute(
                select(Ledger.timezone, Ledger.base_currency).where(
                    Ledger.id == access.ledger_id
                )
            ).one_or_none()
            if ledger is None:
                raise ReportStateConflict
            try:
                today = now.astimezone(ZoneInfo(ledger.timezone)).date()
            except (ValueError, ZoneInfoNotFoundError):
                raise ReportStateConflict from None
            week_from = today - timedelta(days=today.weekday())
            week_to = week_from + timedelta(days=6)
            month = _month_key(today.year, today.month)
            year, index = divmod(today.year * 12 + today.month - 2, 12)
            previous_month = _month_key(year, index + 1)
            month_from, month_to = month_bounds(month)
            previous_from, previous_to = month_bounds(previous_month)
            parents = report_parents(
                ledger_id=access.ledger_id,
                first=previous_from,
                last=max(month_to, week_to),
            )
            validate_parents(
                connection=connection, parents=parents, ledger_id=access.ledger_id
            )
            p = parents.c
            outflow = p.direction == "outflow"
            periods = {
                "today": (today, today),
                "week": (week_from, week_to),
                "month": (month_from, month_to),
            }
            sums = {
                **{
                    key: and_(outflow, p.occurred_on.between(first, last))
                    for key, (first, last) in periods.items()
                },
                "inflows": and_(
                    p.direction == "inflow", p.occurred_on.between(month_from, month_to)
                ),
                "previous": and_(
                    outflow, p.occurred_on.between(previous_from, previous_to)
                ),
            }
            totals = {
                row["currency"]: {key: row[key] for key in sums}
                for row in connection.execute(
                    select(
                        p.currency,
                        *(
                            type_coerce(
                                func.coalesce(
                                    func.sum(p.amount).filter(condition), Decimal(0)
                                ),
                                Numeric(),
                            ).label(key)
                            for key, condition in sums.items()
                        ),
                    ).group_by(p.currency)
                ).mappings()
            }
            categories = {
                key: _glance_categories(
                    connection=connection,
                    parents=parents,
                    ledger_id=access.ledger_id,
                    first=first,
                    last=last,
                )
                for key, (first, last) in periods.items()
            }
            zero = dict.fromkeys(sums, Decimal(0))
            order = [
                ledger.base_currency,
                *sorted(totals.keys() - {ledger.base_currency}),
            ]
            currencies = []
            for currency in order:
                values = totals.get(currency, zero)
                spent = {
                    key: GlanceSpending(
                        outflows=format_report_money(values[key]),
                        top_categories=categories[key].get(currency, []),
                    )
                    for key in periods
                }
                currencies.append(
                    GlanceCurrency(
                        currency=currency,
                        today=spent["today"],
                        week=spent["week"],
                        month=GlanceMonth(
                            outflows=spent["month"].outflows,
                            top_categories=spent["month"].top_categories,
                            inflows=format_report_money(values["inflows"]),
                            net=format_report_money(
                                values["inflows"] - values["month"], signed=True
                            ),
                            previous_outflows=format_report_money(values["previous"]),
                            change=format_report_money(
                                values["month"] - values["previous"], signed=True
                            ),
                        ),
                    )
                )
            result = GlanceReport(
                today=today,
                week_from=week_from,
                week_to=week_to,
                month=month,
                month_from=month_from,
                month_to=month_to,
                previous_month=previous_month,
                currencies=currencies,
            )
    except ValidationError:
        raise ReportStateConflict from None
    return result
