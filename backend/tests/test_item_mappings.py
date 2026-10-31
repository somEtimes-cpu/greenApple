"""Explicit item confirmations and deterministic Decimal confidence."""

from decimal import Decimal, localcontext
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.merchants.items import mapping_confidence
from app.proposals.contracts import ConfirmedProposalItem, ProposalAccept
from app.transactions.contracts import TransactionItemPatch


@pytest.mark.parametrize(
    "count, expected",
    [
        (1, "0.5000"),
        (2, "0.6667"),
        (3, "0.7500"),
        (7, "0.8750"),
        (31, "0.9688"),
        (19999, "1.0000"),
    ],
)
def test_confidence_decimal_fixtures_ignore_ambient_precision(
    count: int, expected: str
) -> None:
    with localcontext() as context:
        context.prec = 2
        actual = mapping_confidence(count)
    assert isinstance(actual, Decimal)
    assert actual == Decimal(expected)
    assert actual.as_tuple().exponent == -4


@pytest.mark.parametrize("count", [0, -1])
def test_confidence_requires_a_positive_observation_count(count: int) -> None:
    with pytest.raises(ValueError):
        mapping_confidence(count)


def test_accept_items_are_optional_and_do_not_change_financial_fields() -> None:
    body = {
        "direction": "outflow",
        "transaction_kind": "purchase",
        "amount": "1.0000",
        "currency": "USD",
        "occurred_on": "2026-10-31",
        "allocations": [{"category_id": str(uuid4()), "amount": "1.0000"}],
    }
    original = ProposalAccept.model_validate(body)
    assert original.items == []
    selected = ProposalAccept.model_validate(
        {**body, "items": [{"item_order": 0, "category_id": None}]}
    )
    assert selected.model_dump(exclude={"items"}) == original.model_dump(
        exclude={"items"}
    )
    with pytest.raises(ValidationError):
        ProposalAccept.model_validate(
            {**body, "items": [{"item_order": 0, "category_id": None}] * 2}
        )


@pytest.mark.parametrize(
    "body",
    [
        {"item_order": -1, "category_id": None},
        {"item_order": 500, "category_id": None},
        {"item_order": True, "category_id": None},
        {"item_order": "0", "category_id": None},
        {"item_order": 0.0, "category_id": None},
        {"item_order": 0},
        {"item_order": 0, "category_id": "not-a-uuid"},
        {"item_order": 0, "category_id": None, "user_confirmed": True},
    ],
)
def test_confirmation_wire_contract_is_strict(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConfirmedProposalItem.model_validate(body)


@pytest.mark.parametrize(
    "body", [{}, {"category_id": "bad"}, {"category_id": None, "quantity": "1"}]
)
def test_patch_requires_only_an_explicit_nullable_category(
    body: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        TransactionItemPatch.model_validate(body)
    assert (
        TransactionItemPatch.model_validate({"category_id": None}).category_id is None
    )
