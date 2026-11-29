"""Offline concept and Gemini indexed-enrichment contracts."""

import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError
from test_gemini_extraction import FakeClient, no_google_network
from test_gemini_semantic import GROCERY, run

from app.extraction.contracts import DocumentExtraction, ExtractedItem
from app.proposals.gemini import PROMPT_VERSION
from app.proposals.semantic import SemanticError
from app.proposals.semantic_contracts import ProposedItem

__all__ = ["no_google_network"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, None),
        ("skincare", "skincare"),
        ("  ＳＫＩＮＣＡＲＥ\t", "skincare"),
        ("Straße  EGGS", "strasse eggs"),
        ("x" * 64, "x" * 64),
    ],
)
def test_concepts_normalize(raw: str | None, expected: str | None) -> None:
    item = ProposedItem(description="Synthetic", confidence=Decimal(1), concept_key=raw)
    assert item.concept_key == expected
    assert ProposedItem(description="Legacy", confidence=Decimal(1)).concept_key is None


@pytest.mark.parametrize("raw", ["", "  ", "x" * 65, "ß" * 33, "skin\x00care", 123, []])
def test_invalid_concepts(raw: Any) -> None:
    with pytest.raises(ValidationError):
        ProposedItem.model_validate(
            {"description": "Synthetic", "confidence": "1", "concept_key": raw}
        )


def test_v4_preserves_objective_facts_and_handles_loose_extraction() -> None:
    extracted = DocumentExtraction(
        items=[
            ExtractedItem(
                raw_description="Synthetic cream",
                quantity=Decimal("0.12345"),
                total_amount=Decimal("1.2300"),
                confidence=Decimal("0.75"),
            ),
            ExtractedItem(
                raw_description="Discount",
                total_amount=Decimal("-1.00"),
                confidence=Decimal(1),
            ),
            ExtractedItem(raw_description="", confidence=Decimal(1)),
        ]
    )
    payload = {
        **json.loads(GROCERY.fake_output()),
        "items": [
            {
                "item_index": 0,
                "category_id": None,
                "concept_key": " SKINCARE ",
                "display_name": "  Skin \n cream ",
            },
            {
                "item_index": 1,
                "category_id": None,
                "concept_key": None,
                "display_name": "x" * 121,
            },
        ],
    }
    client = FakeClient(json.dumps(payload))
    result = run(client, extraction=extracted)
    assert result.prompt_version == PROMPT_VERSION == "gemini-semantic-v6"
    assert len(result.proposal.items) == 2
    first, discount = result.proposal.items
    assert first.description == "Synthetic cream" and first.concept_key == "skincare"
    # The receipt text stays as read; the readable name is tidied beside it.
    assert first.display_name == "Skin cream"
    # An unusable name is dropped, never truncated, and doesn't fail the receipt.
    assert discount.display_name is None
    assert first.quantity is None and first.total_amount == Decimal("1.2300")
    assert discount.total_amount is None and discount.concept_key is None
    assert result.raw_output == json.loads(client.payload)


@pytest.mark.parametrize("indices", [[0, 0], [1], [-1], [500]])
def test_index_choices_cannot_invent_or_duplicate_items(indices: list[int]) -> None:
    extraction = DocumentExtraction(
        items=[ExtractedItem(raw_description="Synthetic", confidence=Decimal(1))]
    )
    payload = {
        **json.loads(GROCERY.fake_output()),
        "items": [
            {
                "item_index": index,
                "category_id": None,
                "concept_key": None,
                "display_name": None,
            }
            for index in indices
        ],
    }
    with pytest.raises(SemanticError):
        run(FakeClient(json.dumps(payload)), extraction=extraction)


def test_upper_bound_indexed_choices() -> None:
    extraction = DocumentExtraction(
        items=[
            ExtractedItem(
                raw_description=f"Synthetic {index}",
                total_amount=Decimal("0.0001"),
                confidence=Decimal(1),
            )
            for index in range(500)
        ]
    )
    payload = {
        **json.loads(GROCERY.fake_output()),
        "items": [
            {
                "item_index": index,
                "category_id": None,
                "concept_key": "x" * 64,
                "display_name": None,
            }
            for index in range(500)
        ],
    }
    client = FakeClient(json.dumps(payload))
    assert len(run(client, extraction=extraction).proposal.items) == 500
    assert client.calls[0]["config"].max_output_tokens == 65536


@pytest.mark.parametrize("raw", ["", "   ", "x" * 121, "Red\x00onions", 7])
def test_invalid_item_names_are_rejected_by_the_contract(raw: Any) -> None:
    with pytest.raises(ValidationError):
        ProposedItem.model_validate(
            {"description": "WT RED ONIONS", "confidence": "1", "display_name": raw}
        )
    item = ProposedItem(
        description="WT RED ONIONS", confidence=Decimal(1), display_name="Red onions"
    )
    assert (item.description, item.display_name) == ("WT RED ONIONS", "Red onions")
