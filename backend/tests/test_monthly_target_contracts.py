"""Independent wire expectations for PEI-028; examples are fictional."""

import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, Inexact, Rounded, localcontext
from importlib import import_module
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support"]


def contracts() -> Any:
    return import_module("app.monthly_targets.contracts")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", "0.0000"),
        ("0.0000", "0.0000"),
        ("0.0001", "0.0001"),
        ("12.3", "12.3000"),
        ("999999999999999.9999", "999999999999999.9999"),
    ],
)
def test_target_exact_amount_is_independent_of_decimal_context(
    raw: str, expected: str
) -> None:
    api = contracts()
    with localcontext() as context:
        context.prec = 2
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        assert api.parse_target_amount(raw) == expected
        assert api.format_target_money(Decimal(raw)) == expected


@pytest.mark.parametrize(
    "case",
    [
        "integer",
        "float",
        "bool",
        "null",
        "decimal",
        "plus",
        "minus",
        "negative_zero",
        "exponent",
        "space",
        "newline",
        "grouping",
        "leading",
        "unicode",
        "empty",
        "dot",
        "fraction",
        "nan",
        "infinity",
        "overflow",
        "fifth_place",
        "trailing_fifth_place",
    ],
)
@private_transaction_failures
def test_target_original_amount_input_is_never_coerced_or_rounded(case: str) -> None:
    api = contracts()
    value = {
        "integer": 1,
        "float": 1.25,
        "bool": True,
        "null": None,
        "decimal": Decimal("1"),
        "plus": "+1",
        "minus": "-1",
        "negative_zero": "-0.0000",
        "exponent": "1e2",
        "space": " 1",
        "newline": "1\n",
        "grouping": "1,000",
        "leading": "01",
        "unicode": "١٢",
        "empty": "",
        "dot": "1.",
        "fraction": ".1",
        "nan": "NaN",
        "infinity": "Infinity",
        "overflow": "1000000000000000",
        "fifth_place": "1.23456",
        "trailing_fifth_place": "1.00000",
    }[case]
    with pytest.raises(api.InvalidMonthlyTargetRequest):
        api.parse_target_amount(value)
    with pytest.raises(ValidationError):
        api.MonthlyTargetCreate(month="2026-09", currency="USD", target_amount=value)


@pytest.mark.parametrize("month", ["0001-01", "2026-09", "9999-12"])
def test_target_month_has_exact_bounded_calendar_identity(month: str) -> None:
    assert contracts().parse_target_month(month) == month


@pytest.mark.parametrize(
    "case", ["zero", "short", "day", "space", "unicode", "low", "high", "type"]
)
@private_transaction_failures
def test_target_month_rejects_noncanonical_input(case: str) -> None:
    api = contracts()
    value = {
        "zero": "0000-01",
        "short": "2026-9",
        "day": "2026-09-01",
        "space": "2026-09 ",
        "unicode": "２０２６-09",
        "low": "2026-00",
        "high": "2026-13",
        "type": 202609,
    }[case]
    with pytest.raises(api.InvalidMonthlyTargetRequest):
        api.parse_target_month(value)


@pytest.mark.parametrize("currency", ["USD", "JPY", "DEM"])
def test_target_currency_accepts_pinned_current_and_historical_codes(
    currency: str,
) -> None:
    selection = contracts().TargetSelectionQuery(month="2026-09", currency=currency)
    assert selection.currency == currency


@pytest.mark.parametrize(
    "currency", ["usd", "US", "USDX", "ＵSD", "ZZZ", "XTS", "XXX", "USD "]
)
@private_transaction_failures
def test_target_currency_uses_the_authoritative_catalog(currency: str) -> None:
    with pytest.raises(ValidationError):
        contracts().TargetSelectionQuery(month="2026-09", currency=currency)


@pytest.mark.parametrize(
    "case", ["omitted", "null", "blank", "trim", "supplementary", "literal"]
)
@private_transaction_failures
def test_target_original_input_and_notes(case: str) -> None:
    api = contracts()
    values: dict[str, Any] = {
        "month": "2026-09",
        "currency": "USD",
        "target_amount": "0",
    }
    expected: str | None = None
    if case != "omitted":
        values["notes"], expected = {
            "null": (None, None),
            "blank": (" \t\n ", None),
            "trim": (" \tFictional note\n ", "Fictional note"),
            "supplementary": ("𐐀" * 500, "𐐀" * 500),
            "literal": ("<b>Fictional</b>", "<b>Fictional</b>"),
        }[case]
    dto = api.MonthlyTargetCreate.model_validate(values)
    ensure(dto.notes == expected and dto.target_amount == "0.0000")
    ensure(("notes" in dto.model_fields_set) == (case != "omitted"))


@pytest.mark.parametrize(
    "case", ["too_long", "control", "surrogate", "number", "boolean"]
)
@private_transaction_failures
def test_target_notes_reject_invalid_retained_text(case: str) -> None:
    value = {
        "too_long": "𐐀" * 501,
        "control": "a\nb",
        "surrogate": "a\ud800b",
        "number": 4,
        "boolean": False,
    }[case]
    with pytest.raises(ValidationError):
        contracts().MonthlyTargetCreate(
            month="2026-09", currency="USD", target_amount="0", notes=value
        )


@private_transaction_failures
def test_target_patch_distinguishes_omission_clear_and_zero() -> None:
    api = contracts()
    amount = api.MonthlyTargetPatch(target_amount="0")
    ensure(
        amount.model_fields_set == {"target_amount"}
        and amount.target_amount == "0.0000"
    )
    for value in (None, " \n "):
        clear = api.MonthlyTargetPatch(notes=value)
        ensure(clear.model_fields_set == {"notes"} and clear.notes is None)
    for values in (
        {},
        {"target_amount": None},
        {"month": "2026-09"},
        {"currency": "USD"},
        {"ledger_id": "forbidden"},
    ):
        with pytest.raises(ValidationError):
            api.MonthlyTargetPatch.model_validate(values)


@private_transaction_failures
def test_target_dtos_are_frozen_strict_private_and_extra_forbidden() -> None:
    api = contracts()
    private = "Fictional private note sentinel"
    values = {
        "month": "2026-09",
        "currency": "USD",
        "target_amount": "12.3",
        "notes": private,
    }
    dto = api.MonthlyTargetCreate.model_validate(values)
    ensure(private not in repr(dto) and private not in str(dto))
    with pytest.raises(ValidationError):
        dto.notes = "changed"
    with pytest.raises(ValidationError) as caught:
        api.MonthlyTargetCreate.model_validate({**values, "authority": private})
    ensure(private not in str(caught.value) and private not in repr(caught.value))
    for name, payload in (
        ("TargetSelectionQuery", {"month": "2026-09", "currency": "USD"}),
        ("MonthlyTargetPatch", {"notes": private}),
        ("TargetCleared", {"cleared": True}),
    ):
        model = getattr(api, name)
        record = model.model_validate(payload)
        ensure(private not in repr(record) and private not in str(record))
        with pytest.raises(ValidationError):
            model.model_validate({**payload, "extra": private})
        with pytest.raises(ValidationError):
            setattr(record, next(iter(payload)), None)
    with pytest.raises(ValidationError):
        api.TargetCleared(cleared=1)


@private_transaction_failures
def test_target_response_requires_every_field_and_canonical_utc_wire() -> None:
    api = contracts()
    values = {
        "id": UUID("12345678-1234-4234-8234-123456789abc"),
        "month": "2026-09",
        "currency": "USD",
        "target_amount": "0",
        "notes": None,
        "created_at": datetime(2026, 9, 1, 1, 2, 3, 4, timezone(timedelta(hours=-5))),
        "updated_at": datetime(2026, 9, 1, 6, 2, 3, 4, UTC),
    }
    dto = api.MonthlyTargetResponse.model_validate(values)
    ensure("2026-09" not in repr(dto) and "12345678" not in str(dto))
    with pytest.raises(ValidationError):
        dto.notes = "changed"
    wire = json.loads(dto.model_dump_json())
    ensure(
        wire
        == {
            **values,
            "id": "12345678-1234-4234-8234-123456789abc",
            "target_amount": "0.0000",
            "created_at": "2026-09-01T06:02:03.000004Z",
            "updated_at": "2026-09-01T06:02:03.000004Z",
        }
    )
    for field in values:
        with pytest.raises(ValidationError):
            api.MonthlyTargetResponse.model_validate(
                {k: v for k, v in values.items() if k != field}
            )
    for changes in (
        {"extra": "forbidden"},
        {"created_at": datetime(2026, 9, 1)},
        {"target_amount": 0},
    ):
        with pytest.raises(ValidationError):
            api.MonthlyTargetResponse.model_validate({**values, **changes})
    selection = api.TargetSelectionResponse(month="2026-09", currency="USD", target=dto)
    ensure(json.loads(selection.model_dump_json())["target"] == wire)
    ensure("2026-09" not in repr(selection) and "12345678" not in str(selection))
    with pytest.raises(ValidationError):
        selection.target = None
    with pytest.raises(ValidationError):
        api.TargetSelectionResponse(
            month="2026-09", currency="USD", target=None, extra=True
        )
    with pytest.raises(ValidationError):
        api.TargetSelectionResponse(month="2026-10", currency="USD", target=dto)
    with pytest.raises(ValidationError):
        api.TargetSelectionResponse(month="2026-09", currency="EUR", target=dto)
    with pytest.raises(ValidationError):
        api.TargetSelectionResponse(month="2026-09", currency="USD")


@pytest.mark.parametrize(
    "case",
    ["float", "integer", "negative", "overprecision", "overflow", "nan", "infinity"],
)
@private_transaction_failures
def test_target_invalid_stored_formatter_state_is_not_an_input_error(case: str) -> None:
    api = contracts()
    value = {
        "float": 1.2,
        "integer": 1,
        "negative": Decimal("-1"),
        "overprecision": Decimal("1.00001"),
        "overflow": Decimal("1000000000000000"),
        "nan": Decimal("NaN"),
        "infinity": Decimal("Infinity"),
    }[case]
    with pytest.raises(api.MonthlyTargetStateConflict):
        api.format_target_money(value)


def test_target_domain_errors_carry_no_payload() -> None:
    api = contracts()
    for name in (
        "InvalidMonthlyTargetRequest",
        "MonthlyTargetNotFound",
        "MonthlyTargetConflict",
        "MonthlyTargetStateConflict",
        "MonthlyTargetUnavailable",
    ):
        error = getattr(api, name)()
        assert not error.__dict__
        assert all(isinstance(value, str) and len(value) < 80 for value in error.args)
