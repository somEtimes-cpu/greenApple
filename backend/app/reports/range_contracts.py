"""Bounded calendar ranges and per-currency cash/personal spending contracts."""

import re
from datetime import date

from pydantic import Field, StrictBool

from app.reports.contracts import (
    AggregateMagnitude,
    AggregateSignedMoney,
    InvalidReportRequest,
    MonthString,
    ReportCategoryId,
    ReportCurrency,
    _PrivateReport,
)

ADJUSTMENT_LIMIT = 200


def report_range(first: object, last: object) -> tuple[date, date]:
    dates = []
    for value in (first, last):
        if type(value) is date:
            dates.append(value)
        elif isinstance(value, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
        ):
            try:
                dates.append(date.fromisoformat(value))
            except ValueError:
                raise InvalidReportRequest from None
        else:
            raise InvalidReportRequest
    start, end = dates
    if start > end or (end.year - start.year) * 12 + end.month - start.month >= 24:
        raise InvalidReportRequest
    return start, end


class CashTotals(_PrivateReport):
    inflows: AggregateMagnitude
    outflows: AggregateMagnitude
    net: AggregateSignedMoney
    transfers_in: AggregateMagnitude
    transfers_out: AggregateMagnitude


class CashMonth(CashTotals):
    month: MonthString


class CashCurrency(CashTotals):
    currency: ReportCurrency
    months: list[CashMonth]


class CashFlowReport(_PrivateReport):
    date_from: date
    date_to: date
    currencies: list[CashCurrency]


class SpendingTotals(_PrivateReport):
    gross: AggregateMagnitude
    refunds: AggregateMagnitude
    reimbursements: AggregateMagnitude
    net: AggregateSignedMoney
    over_adjusted: StrictBool


class SpendingCategory(SpendingTotals):
    category_id: ReportCategoryId
    name: str = Field(min_length=1, max_length=100)
    is_unclassified: StrictBool


class SpendingCurrency(SpendingTotals):
    currency: ReportCurrency
    unattributed_reimbursement: AggregateMagnitude
    categories: list[SpendingCategory]


class SpendingAdjustment(_PrivateReport):
    original_transaction_id: ReportCategoryId
    original_date: date
    currency: ReportCurrency
    amount: AggregateMagnitude
    relation_id: ReportCategoryId | None
    group_id: ReportCategoryId | None
    counterpart_transaction_id: ReportCategoryId | None
    counterpart_date: date = Field(
        description="Refund date, or latest active payment date for a pooled group."
    )


class PersonalSpendingReport(_PrivateReport):
    date_from: date
    date_to: date
    currencies: list[SpendingCurrency]
    adjustments: list[SpendingAdjustment] = Field(max_length=ADJUSTMENT_LIMIT)
    truncated: StrictBool


MERCHANT_LIMIT = 20


class SpendingMerchant(SpendingTotals):
    merchant_id: ReportCategoryId | None
    name: str = Field(min_length=1, max_length=255)


class MerchantCurrency(_PrivateReport):
    currency: ReportCurrency
    merchants: list[SpendingMerchant] = Field(max_length=MERCHANT_LIMIT)
    truncated: StrictBool


class MerchantSpendingReport(_PrivateReport):
    date_from: date
    date_to: date
    currencies: list[MerchantCurrency]


GLANCE_CATEGORY_LIMIT = 5


class GlanceCategory(_PrivateReport):
    category_id: ReportCategoryId
    name: str = Field(min_length=1, max_length=100)
    is_unclassified: StrictBool
    outflows: AggregateMagnitude


class GlanceSpending(_PrivateReport):
    """Money out in one period and the categories it went to, largest first."""

    outflows: AggregateMagnitude
    top_categories: list[GlanceCategory] = Field(max_length=GLANCE_CATEGORY_LIMIT)


class GlanceMonth(GlanceSpending):
    """The month adds money in, net, and money out against all of last month."""

    inflows: AggregateMagnitude
    net: AggregateSignedMoney
    previous_outflows: AggregateMagnitude
    change: AggregateSignedMoney


class GlanceCurrency(_PrivateReport):
    currency: ReportCurrency
    today: GlanceSpending
    week: GlanceSpending
    month: GlanceMonth


class GlanceReport(_PrivateReport):
    """Calendar periods in the ledger timezone; weeks run Monday to Sunday.

    The ledger base currency always comes first, zero-filled when unused.
    """

    today: date
    week_from: date
    week_to: date
    month: MonthString
    month_from: date
    month_to: date
    previous_month: MonthString
    currencies: list[GlanceCurrency] = Field(min_length=1)
