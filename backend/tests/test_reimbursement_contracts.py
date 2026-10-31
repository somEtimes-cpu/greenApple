"""Exact reimbursement wire values and complete automatic lifecycle table."""

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.reimbursements.contracts import (
    ExpensePut,
    GroupCreate,
    GroupPatch,
    GroupStatusChange,
    PaymentPut,
)
from app.reimbursements.state import derived_status


@pytest.mark.parametrize("current", ["submitted", "partially_reimbursed", "reimbursed"])
@pytest.mark.parametrize(
    "paid,target,expected",
    [
        ("0", "10", "submitted"),
        ("0.0001", "10", "partially_reimbursed"),
        ("10", "10", "reimbursed"),
        ("11", "10", "reimbursed"),
        ("0", "0", "reimbursed"),
    ],
)
def test_derived_lifecycle(current: str, paid: str, target: str, expected: str) -> None:
    assert derived_status(current, Decimal(paid), Decimal(target)) == expected


@pytest.mark.parametrize("current", ["open", "closed", "cancelled"])
@pytest.mark.parametrize("paid", ["0", "5", "10", "15"])
def test_manual_statuses_are_sticky(current: str, paid: str) -> None:
    assert derived_status(current, Decimal(paid), Decimal("10")) == current


@pytest.mark.parametrize(
    "value", [0, 0.1, True, "-1", "1e1", "NaN", "0.00001", "1000000000000000", None]
)
def test_invalid_money(value: Any) -> None:
    for cls, field in (
        (ExpensePut, "reimbursable_amount"),
        (PaymentPut, "applied_amount"),
    ):
        with pytest.raises(ValidationError):
            cls.model_validate({field: value})


def test_defaults_zero_and_precision() -> None:
    assert ExpensePut().reimbursable_amount is None
    assert ExpensePut().claim_status == "planned"
    assert ExpensePut(reimbursable_amount="0").reimbursable_amount == "0.0000"
    assert PaymentPut(applied_amount="0.0001").applied_amount == "0.0001"
    with pytest.raises(ValidationError):
        PaymentPut(applied_amount="0")


@pytest.mark.parametrize(
    "cls,body",
    [
        (GroupCreate, {"name": "Claim", "currency": "USD"}),
        (GroupPatch, {}),
        (GroupStatusChange, {"status": "submitted"}),
    ],
)
def test_only_derived_amount_is_ignored(cls: Any, body: dict[str, Any]) -> None:
    expected = cls.model_validate(body)
    assert (
        cls.model_validate(body | {"reimbursed_amount": {"anything": "ignored"}})
        == expected
    )
    with pytest.raises(ValidationError):
        cls.model_validate(body | {"ledger_id": "forged"})


def test_required_fields_cannot_be_nulled() -> None:
    for body in ({"name": None}, {"currency": None}):
        with pytest.raises(ValidationError):
            GroupPatch.model_validate(body)
    with pytest.raises(ValidationError):
        GroupStatusChange.model_validate(
            {"status": "submitted", "submitted_amount": None}
        )
