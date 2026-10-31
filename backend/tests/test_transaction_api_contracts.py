import json
from datetime import UTC, date, datetime
from decimal import Inexact, localcontext
from importlib import import_module, util
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support"]


def contracts() -> Any:
    ensure(util.find_spec("app.transactions.contracts") is not None)
    return import_module("app.transactions.contracts")


def create_data(**changes: Any) -> dict[str, Any]:
    return {
        "direction": "outflow",
        "transaction_kind": "purchase",
        "amount": "12",
        "currency": "USD",
        "occurred_on": "2026-01-02",
        "allocations": [],
        **changes,
    }


@pytest.mark.parametrize(
    "case",
    [
        "zero",
        "quantum",
        "maximum",
        "fraction",
        "int",
        "float",
        "bool",
        "negative",
        "negative_zero",
        "positive_sign",
        "exponent",
        "leading_zero",
        "unicode",
        "space",
        "empty_fraction",
        "no_integer",
        "extra_scale",
        "too_big",
    ],
)
@private_transaction_failures
def test_money_wire_requires_ascii_string(case: str) -> None:
    module = contracts()
    examples = {
        "zero": ("0", "0.0000"),
        "quantum": ("0.0001", "0.0001"),
        "maximum": ("999999999999999.9999", "999999999999999.9999"),
        "fraction": ("1.23", "1.2300"),
        "int": (12, None),
        "float": (12.25, None),
        "bool": (True, None),
        "negative": ("-12", None),
        "negative_zero": ("-0", None),
        "positive_sign": ("+12", None),
        "exponent": ("1e1", None),
        "leading_zero": ("01", None),
        "unicode": ("１２", None),
        "space": (" 12", None),
        "empty_fraction": ("1.", None),
        "no_integer": (".1", None),
        "extra_scale": ("1.00000", None),
        "too_big": ("1000000000000000", None),
    }
    value, want = examples[case]
    with localcontext() as context:
        context.prec = 2
        context.traps[Inexact] = True
        if want is None:
            with pytest.raises(ValidationError):
                module.TransactionCreate.model_validate(create_data(amount=value))
        else:
            assert isinstance(value, str)
            parsed = module.TransactionCreate.model_validate(create_data(amount=value))
            ensure(parsed.amount == want)
            ensure(value not in repr(parsed) and value not in str(parsed))


@private_transaction_failures
def test_transaction_wire_field_sets() -> None:
    module = contracts()
    fields = {
        "direction",
        "transaction_kind",
        "amount",
        "currency",
        "occurred_on",
        "occurred_at",
        "merchant_display_name",
        "source_name",
        "payment_method_id",
        "notes",
        "allocations",
    }
    ensure(
        set(module.TransactionCreate.model_fields)
        == fields
        == set(module.TransactionPatch.model_fields)
    )
    ensure(set(module.ManualAllocationInput.model_fields) == {"category_id", "amount"})
    for authority in (
        "id",
        "ledger_id",
        "created_by_user_id",
        "status",
        "role",
        "created_at",
        "updated_at",
        "source",
        "confidence",
        "user_confirmed",
    ):
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate(
                create_data(**{authority: "forbidden"})
            )
    for required in (
        "direction",
        "transaction_kind",
        "amount",
        "currency",
        "occurred_on",
        "allocations",
    ):
        values = create_data()
        del values[required]
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate(values)
    key = uuid4()
    child = {"category_id": str(key), "amount": "12"}
    ensure(
        module.TransactionCreate.model_validate_json(
            json.dumps(create_data(allocations=[child]))
        )
        .allocations[0]
        .category_id
        == key
    )
    for forbidden in ("id", "ledger_id", "source", "confidence", "user_confirmed"):
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate_json(
                json.dumps(create_data(allocations=[{**child, forbidden: "forbidden"}]))
            )
    for amount in ("0", "0.0000"):
        with pytest.raises(ValidationError):
            module.ManualAllocationInput.model_validate({**child, "amount": amount})
    ensure(
        len(
            module.TransactionCreate.model_validate(
                create_data(allocations=[child] * 100)
            ).allocations
        )
        == 100
    )
    with pytest.raises(ValidationError):
        module.TransactionCreate.model_validate(create_data(allocations=[child] * 101))
    ensure(
        module.TransactionCreate.model_validate(
            create_data(amount="0", allocations=[])
        ).allocations
        == []
    )
    for direction, kind in (
        ("inflow", "purchase"),
        ("outflow", "income"),
        ("outflow", "refund"),
        ("outflow", "reimbursement"),
    ):
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate(
                create_data(direction=direction, transaction_kind=kind)
            )


@private_transaction_failures
def test_patch_omission_and_null() -> None:
    module = contracts()
    parsed = module.TransactionPatch.model_validate({"notes": None})
    ensure(parsed.model_fields_set == {"notes"} and parsed.allocations is None)
    ensure(
        module.TransactionPatch.model_validate({"allocations": []}).model_fields_set
        == {"allocations"}
    )
    with pytest.raises(ValidationError):
        module.TransactionPatch.model_validate({})
    for name in (
        "direction",
        "transaction_kind",
        "amount",
        "currency",
        "occurred_on",
        "allocations",
    ):
        with pytest.raises(ValidationError):
            module.TransactionPatch.model_validate({name: None})
    for name in (
        "occurred_at",
        "merchant_display_name",
        "source_name",
        "payment_method_id",
        "notes",
    ):
        ensure(
            getattr(module.TransactionPatch.model_validate({name: None}), name) is None
        )


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "date_short",
        "date_invalid",
        "naive",
        "lowercase",
        "unknown_offset",
        "leap_second",
        "end_of_day",
        "excess_fraction",
        "utc_underflow",
        "utc_overflow",
        "offset_invalid",
    ],
)
@private_transaction_failures
def test_date_and_instant_original_input(case: str) -> None:
    module = contracts()
    values = {
        "valid": ("2026-01-01", "2026-01-02T01:02:03.123456+03:00"),
        "date_short": ("2026-1-1", None),
        "date_invalid": ("2026-02-30", None),
        "naive": ("2026-01-01", "2026-01-01T00:00:00"),
        "lowercase": ("2026-01-01", "2026-01-01t00:00:00z"),
        "unknown_offset": ("2026-01-01", "2026-01-01T00:00:00-00:00"),
        "leap_second": ("2026-01-01", "2026-01-01T00:00:60Z"),
        "end_of_day": ("2026-01-01", "2026-01-01T24:00:00Z"),
        "excess_fraction": ("2026-01-01", "2026-01-01T00:00:00.1234567Z"),
        "utc_underflow": ("0001-01-01", "0001-01-01T00:00:00+01:00"),
        "utc_overflow": ("9999-12-31", "9999-12-31T23:59:59-01:00"),
        "offset_invalid": ("2026-01-01", "2026-01-01T00:00:00+24:00"),
    }
    business, instant = values[case]
    if case == "valid":
        parsed = module.TransactionCreate.model_validate(
            create_data(occurred_on=business, occurred_at=instant)
        )
        ensure(
            parsed.occurred_on == date(2026, 1, 1)
            and parsed.occurred_at == datetime(2026, 1, 1, 22, 2, 3, 123456, UTC)
        )
    else:
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate(
                create_data(occurred_on=business, occurred_at=instant)
            )


@private_transaction_failures
def test_text_limits_and_normalization() -> None:
    module = contracts()
    parsed = module.TransactionCreate.model_validate(
        create_data(
            merchant_display_name="  Private  Merchant  ",
            source_name="\u2003Source\u2003",
            notes="  first\r\nsecond\rthird\tend  ",
        )
    )
    ensure(
        parsed.merchant_display_name == "Private  Merchant"
        and parsed.source_name == "Source"
        and parsed.notes == "first\nsecond\nthird\tend"
    )
    for name in ("merchant_display_name", "source_name"):
        for value in ("\tName", "Name\n", "x\x00x", "x\ud800x", " " * 3, "x" * 256, 12):
            with pytest.raises(ValidationError):
                module.TransactionCreate.model_validate(create_data(**{name: value}))
        ensure(
            len(
                getattr(
                    module.TransactionCreate.model_validate(
                        create_data(**{name: "x" * 255})
                    ),
                    name,
                )
            )
            == 255
        )
    for value in (" \n\t", "x\x00x", "x\udfff", "x" * 4001, 12):
        with pytest.raises(ValidationError):
            module.TransactionCreate.model_validate(create_data(notes=value))
    ensure(
        len(
            module.TransactionCreate.model_validate(
                create_data(notes="\U0001f600" * 4000)
            ).notes.encode("utf-8")
        )
        == 16000
    )


@private_transaction_failures
def test_public_detail_shape_and_legacy_text() -> None:
    module = contracts()
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    values = {
        "id": uuid4(),
        **create_data(amount="12.0000", occurred_on=date(2026, 1, 2)),
        "occurred_at": None,
        "merchant_display_name": "  " + "m" * 300,
        "source_name": None,
        "payment_method_id": None,
        "notes": "n" * 5000,
        "currency": "ZZZ",
        "status": "confirmed",
        "created_at": now,
        "updated_at": now,
        "allocations": [{"category_id": uuid4(), "amount": "12.0000"}],
    }
    parsed = module.TransactionDetail.model_validate(values)
    result = json.loads(parsed.model_dump_json())
    ensure(
        set(result)
        == {
            "id",
            "direction",
            "transaction_kind",
            "amount",
            "currency",
            "occurred_on",
            "occurred_at",
            "merchant_display_name",
            "source_name",
            "payment_method_id",
            "notes",
            "status",
            "created_at",
            "updated_at",
            "allocations",
            "items",
        }
    )
    ensure(
        result["created_at"] == result["updated_at"] == "2026-01-02T03:04:05.000000Z"
    )
    ensure(
        result["merchant_display_name"] == values["merchant_display_name"]
        and result["notes"] == values["notes"]
        and result["currency"] == "ZZZ"
    )
    ensure(set(result["allocations"][0]) == {"category_id", "amount"})
    ensure(
        set(module.TransactionSummary.model_fields)
        == set(result) - {"notes", "allocations", "items"}
    )
    ensure(
        set(module.TransactionListResponse.model_fields)
        == {"transactions", "next_cursor"}
    )
