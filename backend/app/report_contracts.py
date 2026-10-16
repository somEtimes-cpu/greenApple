"""Exact monthly report values, separate from per-transaction money limits."""

import re
from calendar import monthrange
from datetime import date
from decimal import Context, Decimal, DecimalException, localcontext
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool

_MAGNITUDE = r"(?:0|[1-9][0-9]{0,33})\.[0-9]{4}"


class _ReportError(Exception):
    code = "report_error"

    def __init__(self) -> None:
        super().__init__(self.code)


class InvalidReportRequest(_ReportError):
    """The monthly report request is invalid."""

    code = "validation_error"


class ReportStateConflict(_ReportError):
    """Contributing stored financial state requires correction."""

    code = "report_state_conflict"


class ReportUnavailable(_ReportError):
    """A complete monthly report is temporarily unavailable."""

    code = "report_unavailable"


def _month(value: str) -> str:
    if (
        re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", value) is None
        or value[:4] == "0000"
    ):
        raise ValueError("Invalid report month")
    return value


def parse_month(value: object) -> str:
    if isinstance(value, str):
        try:
            return _month(value)
        except ValueError:
            pass
    raise InvalidReportRequest from None


def month_bounds(month: str) -> tuple[date, date]:
    valid = parse_month(month)
    year, number = int(valid[:4]), int(valid[5:])
    return date(year, number, 1), date(year, number, monthrange(year, number)[1])


def _count(value: str) -> str:
    if (
        re.fullmatch(r"(?:0|[1-9][0-9]{0,18})", value) is None
        or int(value) > 9223372036854775807
    ):
        raise ValueError("Invalid report count")
    return value


def _magnitude(value: str) -> str:
    if re.fullmatch(_MAGNITUDE, value) is None:
        raise ValueError("Invalid report magnitude")
    return value


def _signed_money(value: str) -> str:
    if re.fullmatch(rf"-?{_MAGNITUDE}", value) is None or value == "-0.0000":
        raise ValueError("Invalid signed report money")
    return value


def _currency(value: str) -> str:
    if re.fullmatch(r"[A-Z]{3}", value) is None:
        raise ValueError("Invalid report currency")
    return value


def _category_id(value: str) -> str:
    if (
        re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value
        )
        is None
    ):
        raise ValueError("Invalid report category identifier")
    return value


MonthString = Annotated[str, Field(strict=True), AfterValidator(_month)]
CountString = Annotated[str, Field(strict=True), AfterValidator(_count)]
AggregateMagnitude = Annotated[str, Field(strict=True), AfterValidator(_magnitude)]
AggregateSignedMoney = Annotated[str, Field(strict=True), AfterValidator(_signed_money)]
ReportCurrency = Annotated[str, Field(strict=True), AfterValidator(_currency)]
ReportCategoryId = Annotated[str, Field(strict=True), AfterValidator(_category_id)]


def format_report_money(value: Decimal, *, signed: bool = False) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ReportStateConflict
    if not signed and value < 0:
        raise ReportStateConflict
    if value.is_zero():
        return "0.0000"
    # Reject extreme exponents before quantization; never round missing precision.
    if not -4 <= value.adjusted() < 34:
        raise ReportStateConflict
    try:
        with localcontext(Context(prec=38)):
            canonical = value.quantize(Decimal("0.0001"))
            if canonical == value:
                return format(canonical, "f")
    except DecimalException:
        pass
    raise ReportStateConflict from None


class _PrivateReport(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )

    def __repr__(self) -> str:
        return "<private monthly report>"

    def __str__(self) -> str:
        return "<private monthly report>"


class CategoryReport(_PrivateReport):
    category_id: ReportCategoryId
    name: str = Field(min_length=1, max_length=100)
    direction_scope: Literal["inflow", "outflow", "both"]
    is_active: StrictBool
    is_unclassified: StrictBool
    inflows: AggregateMagnitude
    outflows: AggregateMagnitude
    net: AggregateSignedMoney


class CurrencyReport(_PrivateReport):
    currency: ReportCurrency
    transaction_count: CountString
    inflows: AggregateMagnitude
    outflows: AggregateMagnitude
    net: AggregateSignedMoney
    categories: list[CategoryReport]


class MonthlyReport(_PrivateReport):
    month: MonthString
    transaction_count: CountString
    currencies: list[CurrencyReport]
