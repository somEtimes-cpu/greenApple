import importlib
import importlib.util
from types import ModuleType

import pytest
from pydantic import ValidationError


def require_contracts() -> ModuleType:
    assert importlib.util.find_spec("app.payment_method_contracts") is not None, (
        "Payment metadata contracts must exist"
    )
    return importlib.import_module("app.payment_method_contracts")


@pytest.mark.parametrize(
    "value",
    [
        None,
        1234,
        True,
        "123",
        "12345",
        "1234\n",
        " 1234",
        "１２３４",
        "١٢٣٤",
        "12-34",
        "0" * 16,
    ],
    ids=lambda _: "invalid",
)
def test_last_four_never_coerces_or_truncates(value: object) -> None:
    contracts = require_contracts()
    with pytest.raises(ValidationError):
        contracts.CardCreate(type="card", last_four=value)


def test_creation_shape_and_descriptor_normalization() -> None:
    contracts = require_contracts()
    card = contracts.CardCreate(type="card", last_four="0012", nickname="  é  ")
    assert card.last_four == "0012" and card.nickname == "é"
    assert contracts.CashCreate(type="cash").nickname is None
    assert "0012" not in repr(card) and "é" not in repr(card)


@pytest.mark.parametrize(
    "field",
    [
        "pan",
        "cvv",
        "cvc",
        "card_number",
        "metadata",
        "ledger_id",
        "id",
        "user_id",
        "active",
        "role",
        "is_system",
    ],
)
def test_unknown_creation_fields_even_null(field: str) -> None:
    contracts = require_contracts()
    with pytest.raises(ValidationError):
        contracts.CardCreate.model_validate(
            {"type": "card", "last_four": "1234", field: None}
        )


@pytest.mark.parametrize("field", ["last_four", "network", "institution"])
def test_cash_forbids_card_fields_even_null(field: str) -> None:
    contracts = require_contracts()
    with pytest.raises(ValidationError):
        contracts.CashCreate.model_validate({"type": "cash", field: None})


@pytest.mark.parametrize(
    "field,limit", [("network", 32), ("nickname", 100), ("institution", 120)]
)
def test_descriptor_bounds_and_controls(field: str, limit: int) -> None:
    contracts = require_contracts()
    contracts.CardCreate.model_validate(
        {"type": "card", "last_four": "1234", field: "é" * limit}
    )
    for value in ("", " \t ", "a" * (limit + 1), "a\x00b", "a\nb", "\ud800", 2, False):
        with pytest.raises(ValidationError):
            contracts.CardCreate.model_validate(
                {"type": "card", "last_four": "1234", field: value}
            )


def test_descriptor_guard_counts_merged_unicode_decimal_digits() -> None:
    contracts = require_contracts()
    contracts.CardCreate(type="card", last_four="0012", nickname="1" * 11)
    contracts.validate_descriptors(nickname="١" * 5, network="２" * 6, institution=None)
    with pytest.raises(contracts.DescriptorLimitExceeded):
        contracts.validate_descriptors(
            nickname="١" * 5, network="２" * 6, institution="a-3"
        )
    with pytest.raises(ValidationError):
        contracts.CardCreate(type="card", last_four="0012", nickname="1-" * 12)


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"active": None},
        {"active": 1},
        {"active": "true"},
        {"type": "card"},
        {"last_four": "1234"},
        {"id": None},
    ],
)
def test_patch_strict_supplied_fields(data: dict[str, object]) -> None:
    contracts = require_contracts()
    with pytest.raises(ValidationError):
        contracts.PaymentMethodPatch.model_validate(data)


def test_patch_null_clears_but_omission_is_not_assignment() -> None:
    contracts = require_contracts()
    patch = contracts.PaymentMethodPatch(nickname=None, active=False)
    assert patch.model_fields_set == {"nickname", "active"}
    assert "network" not in patch.model_fields_set
    schema = contracts.PaymentMethodPatch.model_json_schema()
    assert schema["additionalProperties"] is False
    assert any(
        v.get("type") == "null" for v in schema["properties"]["nickname"]["anyOf"]
    )
