from datetime import date
from decimal import (
    ROUND_DOWN,
    ROUND_UP,
    Decimal,
    Inexact,
    Rounded,
    getcontext,
    localcontext,
)
from importlib import import_module
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support"]


@pytest.mark.parametrize(
    ("month", "first", "last"),
    [
        ("0001-01", date(1, 1, 1), date(1, 1, 31)),
        ("1900-02", date(1900, 2, 1), date(1900, 2, 28)),
        ("2000-02", date(2000, 2, 1), date(2000, 2, 29)),
        ("2024-02", date(2024, 2, 1), date(2024, 2, 29)),
        ("2026-02", date(2026, 2, 1), date(2026, 2, 28)),
        ("2026-09", date(2026, 9, 1), date(2026, 9, 30)),
        ("9999-12", date(9999, 12, 1), date(9999, 12, 31)),
    ],
)
@private_transaction_failures
def test_month_bounds_extremes(month: str, first: date, last: date) -> None:
    contracts = import_module("app.reports.contracts")
    ensure(contracts.parse_month(month) == month)
    ensure(contracts.month_bounds(month) == (first, last))
    ensure(TypeAdapter(contracts.MonthString).validate_python(month) == month)


@pytest.mark.parametrize(
    "value",
    [
        None,
        202609,
        True,
        b"2026-09",
        "",
        "0000-01",
        "10000-01",
        "2026-00",
        "2026-13",
        "2026-9",
        "26-09",
        " 2026-09",
        "2026-09 ",
        "2026-09\n",
        "2026-09-01",
        "２０２６-０９",
        "٢٠٢٦-٠٩",
    ],
)
@private_transaction_failures
def test_month_rejects_noncanonical_input(value: object) -> None:
    contracts = import_module("app.reports.contracts")
    with pytest.raises(contracts.InvalidReportRequest):
        contracts.parse_month(value)
    with pytest.raises(ValidationError):
        TypeAdapter(contracts.MonthString).validate_python(value)


@pytest.mark.parametrize(
    ("raw", "signed", "expected"),
    [
        ("0", False, "0.0000"),
        ("-0.0000", True, "0.0000"),
        ("0.1000", False, "0.1000"),
        ("0.200000", False, "0.2000"),
        ("-0.0001", True, "-0.0001"),
        ("1999999999999999.9998", False, "1999999999999999.9998"),
        (
            "9999999999999999999999999999999999.9999",
            False,
            "9999999999999999999999999999999999.9999",
        ),
        (
            "-9999999999999999999999999999999999.9999",
            True,
            "-9999999999999999999999999999999999.9999",
        ),
    ],
)
@pytest.mark.parametrize("rounding", [ROUND_DOWN, ROUND_UP])
@private_transaction_failures
def test_report_money_exact_and_large(
    raw: str, signed: bool, expected: str, rounding: str
) -> None:
    contracts = import_module("app.reports.contracts")
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.rounding = rounding
        ambient.traps[Inexact] = True
        ambient.traps[Rounded] = True
        before = ambient.copy()
        ensure(contracts.format_report_money(Decimal(raw), signed=signed) == expected)
        current = getcontext()
        ensure(current.prec == before.prec and current.rounding == before.rounding)
        ensure(current.traps == before.traps and current.flags == before.flags)


@pytest.mark.parametrize(
    ("raw", "signed"),
    [
        ("-0.0001", False),
        ("0.00001", False),
        ("-0.00001", True),
        ("10000000000000000000000000000000000", False),
        ("NaN", False),
        ("sNaN", True),
        ("Infinity", False),
        ("-Infinity", True),
        ("1E+999999999", False),
        ("1E-999999999", False),
    ],
)
@private_transaction_failures
def test_report_money_rejects_loss_or_overflow(raw: str, signed: bool) -> None:
    contracts = import_module("app.reports.contracts")
    with pytest.raises(contracts.ReportStateConflict):
        contracts.format_report_money(Decimal(raw), signed=signed)


@pytest.mark.parametrize(
    ("alias", "valid", "invalid"),
    [
        (
            "CountString",
            ["0", "1", "9007199254740993", "9223372036854775807"],
            ["-1", "+1", "01", "1.0", "9223372036854775808", "１", "1\n"],
        ),
        (
            "AggregateMagnitude",
            ["0.0000", "0.0001", "9999999999999999999999999999999999.9999"],
            [
                "-0.0000",
                "-0.0001",
                "+1.0000",
                "01.0000",
                "1.000",
                "1.00000",
                "1e0",
                "1,000.0000",
                "10000000000000000000000000000000000.0000",
                "1.0000\n",
            ],
        ),
        (
            "AggregateSignedMoney",
            ["0.0000", "-0.0001", "-9999999999999999999999999999999999.9999"],
            [
                "-0.0000",
                "+1.0000",
                "-01.0000",
                "1.00000",
                "NaN",
                " 1.0000",
                "-10000000000000000000000000000000000.0000",
            ],
        ),
    ],
)
@private_transaction_failures
def test_report_wire_numbers_are_strict_strings(
    alias: str, valid: list[str], invalid: list[str]
) -> None:
    contracts = import_module("app.reports.contracts")
    adapter = TypeAdapter(getattr(contracts, alias))
    for value in valid:
        ensure(adapter.validate_python(value) == value)
    for bad in [*invalid, "", 0, 1.0, True, Decimal("1"), None, b"1.0000"]:
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def category_values() -> dict[str, Any]:
    return {
        "category_id": "12345678-abcd-4321-abcd-123456789abc",
        "name": "Synthetic category",
        "direction_scope": "both",
        "is_active": False,
        "is_unclassified": False,
        "inflows": "0.1000",
        "outflows": "0.2000",
        "net": "-0.1000",
    }


@private_transaction_failures
def test_report_records_require_all_fields_and_hide_values() -> None:
    contracts = import_module("app.reports.contracts")
    category = category_values()
    currency = {
        "currency": "ZZZ",
        "transaction_count": "9007199254740993",
        "inflows": "0.1000",
        "outflows": "0.2000",
        "net": "-0.1000",
        "categories": [category],
    }
    report = {
        "month": "2026-09",
        "transaction_count": "9007199254740993",
        "currencies": [currency],
    }
    for model, values in (
        (contracts.CategoryReport, category),
        (contracts.CurrencyReport, currency),
        (contracts.MonthlyReport, report),
    ):
        record = model.model_validate(values)
        ensure(record.model_dump(mode="json") == values)
        for private in ("Synthetic category", category["category_id"], "0.2000"):
            ensure(private not in repr(record) and private not in str(record))
        for field in values:
            missing = dict(values)
            del missing[field]
            with pytest.raises(ValidationError):
                model.model_validate(missing)
        with pytest.raises(ValidationError):
            model.model_validate({**values, "unexpected": "synthetic"})
        field = next(iter(values))
        with pytest.raises(ValidationError):
            setattr(record, field, values[field])


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("category_id", "12345678-ABCD-4321-ABCD-123456789ABC"),
        ("category_id", "12345678abcd4321abcd123456789abc"),
        ("name", ""),
        ("name", "x" * 101),
        ("direction_scope", "unknown"),
        ("is_active", 1),
        ("is_unclassified", "false"),
    ],
)
@private_transaction_failures
def test_category_report_rejects_invalid_metadata(field: str, invalid: object) -> None:
    contracts = import_module("app.reports.contracts")
    with pytest.raises(ValidationError):
        contracts.CategoryReport.model_validate({**category_values(), field: invalid})


@pytest.mark.parametrize("currency", ["usd", "US", "USDD", "ＵＳＤ", "USD\n"])
@private_transaction_failures
def test_currency_report_rejects_noncanonical_code(currency: str) -> None:
    contracts = import_module("app.reports.contracts")
    with pytest.raises(ValidationError):
        contracts.CurrencyReport.model_validate(
            {
                "currency": currency,
                "transaction_count": "0",
                "inflows": "0.0000",
                "outflows": "0.0000",
                "net": "0.0000",
                "categories": [],
            }
        )
