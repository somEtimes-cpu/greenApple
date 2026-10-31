"""Canonical changes independent of spelling, ordering or provenance."""

from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID

import pytest

from app.corrections.service import canonical_transaction, diff_corrections
from app.proposals.semantic_contracts import AllocationCandidate, TransactionCandidate

FALLBACK = UUID(int=1)
CATEGORY = UUID(int=2)


def snapshot(**changes: Any) -> dict[str, Any]:
    allocations = changes.pop("allocations", [(None, "12.5")])
    candidate = TransactionCandidate(
        direction="outflow",
        transaction_kind="purchase",
        amount=Decimal("12.5"),
        currency="USD",
        occurred_on=date(2026, 10, 31),
        merchant_display_name="Shop",
        notes=None,
    ).model_copy(update=changes)
    return canonical_transaction(
        candidate,
        allocations=[
            AllocationCandidate(
                category_id=key,
                category_name="Synthetic",
                amount=Decimal(amount),
                confidence=Decimal(1),
            )
            for key, amount in allocations
        ],
        unclassified_id=FALLBACK,
    )


def test_equal_precision_order_and_normalized_strings() -> None:
    before = snapshot(allocations=[(None, "2.5"), (CATEGORY, "10")], notes="one\ntwo")
    with localcontext() as ctx:
        ctx.prec = 2
        after = snapshot(
            amount=Decimal("12.5000"),
            merchant_display_name=" Shop ",
            allocations=[(CATEGORY, "10.0000"), (FALLBACK, "2.5000")],
            notes=" one\r\ntwo ",
        )
    assert diff_corrections(before, after) == []
    assert after["amount"] == "12.5000"
    assert after["allocations"] == [
        {"category_id": None, "amount": "2.5000"},
        {"category_id": str(CATEGORY), "amount": "10.0000"},
    ]


@pytest.mark.parametrize(
    ("field", "value", "canonical"),
    [
        ("occurred_on", date(2026, 11, 1), "2026-11-01"),
        ("merchant_display_name", "Other", "Other"),
        ("direction", "inflow", "inflow"),
        ("amount", Decimal("12.51"), "12.5100"),
        ("currency", "JPY", "JPY"),
        ("payment_method_id", CATEGORY, str(CATEGORY)),
        ("notes", "New note", "New note"),
        (
            "allocations",
            [(CATEGORY, "12.50")],
            [{"category_id": str(CATEGORY), "amount": "12.5000"}],
        ),
    ],
)
def test_each_field_is_one_change(field: str, value: Any, canonical: Any) -> None:
    before, after = snapshot(), snapshot(**{field: value})
    changes = diff_corrections(before, after)
    assert len(changes) == 1
    assert changes[0].field_name == field
    assert changes[0].previous_value == before[field]
    assert changes[0].corrected_value == canonical


def test_split_and_unclassified_transitions_are_one_field() -> None:
    before = snapshot(allocations=[(CATEGORY, "12.5")])
    for after in [snapshot(), snapshot(allocations=[(CATEGORY, "10"), (None, "2.5")])]:
        changes = diff_corrections(before, after)
        assert len(changes) == 1 and changes[0].field_name == "allocations"


def test_unknowns_and_clearing_values() -> None:
    unknown = snapshot(
        amount=None,
        currency=None,
        occurred_on=None,
        direction=None,
        merchant_display_name=None,
        payment_method_id=None,
        notes=None,
    )
    known = snapshot(payment_method_id=CATEGORY, notes="note")
    forward = diff_corrections(unknown, known)
    assert len(forward) == 7 and all(c.previous_value is None for c in forward)
    reverse = diff_corrections(known, unknown)
    assert len(reverse) == 7 and all(c.corrected_value is None for c in reverse)
    assert diff_corrections(unknown, unknown) == []


def test_zero_sign_and_currency_do_not_change_precision() -> None:
    assert (
        diff_corrections(
            snapshot(amount=Decimal("-0.0000"), currency="JPY", allocations=[]),
            snapshot(amount=Decimal("0"), currency="JPY", allocations=[]),
        )
        == []
    )
    assert snapshot(amount=Decimal("0.0001"), currency="JPY")["amount"] == "0.0001"
