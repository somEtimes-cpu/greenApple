"""Bounded opaque options and structured names only."""

from decimal import Decimal
from uuid import UUID

import pytest
from test_semantic import context, extraction, proposal

from app.decision_shadow.inputs import shadow_state
from app.decision_shadow.service import shadow_options
from app.extraction.contracts import ConfidenceField, ExtractedItem
from app.proposals.semantic_contracts import ContextCategory


@pytest.mark.parametrize("direction", ["inflow", "outflow", None])
def test_mapping_direction_and_truncation(direction: str | None) -> None:
    ctx = context()
    ctx.categories[:] = [
        ContextCategory(
            id=UUID(int=i + 1), name=f"Category {i}", direction_scope="outflow"
        )
        for i in range(55)
    ]
    ctx.categories.extend(
        [ContextCategory(id=UUID(int=100), name="Income", direction_scope="inflow")]
    )
    assert set(ctx.model_dump(mode="json")["categories"][0]) == {"id", "name"}
    options = shadow_options(ctx, direction)
    assert len(options.criteria) == {"inflow": 1, "outflow": 50, None: 0}[direction]
    assert options.truncated == (direction == "outflow")
    assert list(options.criteria) == [f"c{i}" for i in range(len(options.criteria))]
    if direction == "outflow":
        assert options.categories["c49"] == UUID(int=50)
        assert options.criteria["c49"] == "Category 49"
    ctx = ctx.model_copy(update={"categories_truncated": True})
    assert shadow_options(ctx, direction).truncated


@pytest.mark.parametrize(
    ("merchant", "source", "expected"),
    [
        ("Shop 123", "Other source", "Shop 123"),
        (None, "Employer", "Employer"),
        ("   ", "Employer", "Employer"),
        ("   ", "\t", None),
        (None, None, None),
    ],
)
def test_typed_state_uses_only_grounded_name(
    merchant: str | None, source: str | None, expected: str | None
) -> None:
    candidate = proposal()
    candidate = candidate.model_copy(
        update={
            "transaction": candidate.transaction.model_copy(
                update={
                    "merchant_display_name": merchant,
                    "source_name": source,
                    "notes": "PRIVATE 18.23 cash eighteen dollars",
                }
            )
        }
    )
    state = shadow_state(
        origin="natural_language", extraction=extraction(), candidate=candidate
    )
    if expected is None:
        assert state is None
    else:
        assert state is not None
        assert state.model_dump(exclude_none=True) == {"merchant": expected}


def test_receipt_state_projects_names_without_prices_or_free_text() -> None:
    document = extraction().model_copy(
        update={
            "merchant_raw": ConfidenceField[str](
                value="Synthetic Shop 123", confidence=Decimal(1)
            ),
            "payment_raw": ConfidenceField[str](
                value="PRIVATE payment", confidence=Decimal(1)
            ),
            "raw_text": "PRIVATE COMPLETE OCR 18.23 cash eighteen dollars",
        }
    )
    document.items[:] = [
        ExtractedItem(
            raw_description="apples",
            quantity=Decimal(2),
            unit_price=Decimal("9.115"),
            total_amount=Decimal("18.23"),
            confidence=Decimal(1),
        )
    ]
    state = shadow_state(origin="evidence", extraction=document, candidate=proposal())
    assert state is not None
    assert state.model_dump(exclude_none=True) == {
        "merchant": "Synthetic Shop 123",
        "items": "apples",
    }


@pytest.mark.parametrize("origin", ["evidence", "manual_assist", "unknown"])
def test_no_supported_input_skips(origin: str) -> None:
    assert shadow_state(origin=origin, extraction=None, candidate=proposal()) is None


def test_input_bounds() -> None:
    document = extraction()
    document.items[:] = [
        ExtractedItem(raw_description="apples " * 100, confidence=Decimal(1))
        for _ in range(500)
    ]
    state = shadow_state(origin="evidence", extraction=document, candidate=proposal())
    assert state is not None and state.items is not None
    assert len(state.items) == 16384
