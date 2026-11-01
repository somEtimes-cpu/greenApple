"""Merchant profile shares use fixed-point strings at the HTTP boundary."""

import json
from decimal import Decimal
from uuid import UUID

import pytest

from app.merchants.contracts import ProfileCategory


@pytest.mark.parametrize(
    ("share", "expected"),
    [
        ("0E-8", "0.00000000"),
        ("1E-8", "0.00000001"),
        ("0.00000100", "0.00000100"),
        ("0.33333333", "0.33333333"),
        ("1.00000000", "1.00000000"),
    ],
)
def test_profile_share_serialization(share: str, expected: str) -> None:
    category = ProfileCategory(
        category_id=UUID(int=1),
        category_name="Groceries",
        transaction_count=1,
        share=Decimal(share),
    )
    assert category.model_dump(mode="json")["share"] == expected
    assert json.loads(category.model_dump_json())["share"] == expected
    assert category.model_dump()["share"] == Decimal(share)
