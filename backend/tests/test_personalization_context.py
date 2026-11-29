"""Offline opaque-choice and bounded-memory acceptance tests."""

import asyncio
import json
from typing import Any, cast
from uuid import UUID

from google import genai
from semantic_eval.cases import CONTEXT
from test_gemini_extraction import FakeClient, no_google_network
from test_gemini_semantic import GROCERY

from app.proposals.gemini import GeminiSemanticProvider
from app.proposals.semantic import interpret
from app.proposals.semantic_contracts import SemanticResult

__all__ = ["no_google_network"]


def run(client: FakeClient, **kwargs: Any) -> SemanticResult:
    return asyncio.run(
        interpret(
            GeminiSemanticProvider(
                api_key="synthetic-key",
                model="gemini-4-argon",
                client=cast(genai.Client, client),
            ),
            **{"extraction": GROCERY.extraction, "context": CONTEXT, **kwargs},
        )
    )


def test_transport_uses_opaque_labels_and_maps_choice_back() -> None:
    client = FakeClient()
    original = client.generate_content

    async def respond(**kwargs: Any) -> Any:
        context = json.loads(kwargs["contents"].parts[1].text.splitlines()[1])
        chosen = context["categories"][0]["id"]
        assert UUID(chosen) != CONTEXT.categories[0].id
        client.payload = json.dumps(
            {**json.loads(GROCERY.fake_output()), "category_id": chosen}
        )
        return await original(**kwargs)

    client.aio.models.generate_content = respond
    result = run(client)
    assert result.proposal.allocations[0].category_id == CONTEXT.categories[0].id
    prompt = str(client.calls[0]["contents"])
    assert all(str(category.id) not in prompt for category in CONTEXT.categories)
    assert result.prompt_version == "gemini-semantic-v6"


def test_real_database_ids_and_unknown_labels_cannot_choose_categories() -> None:
    for key in (CONTEXT.categories[0].id, UUID(int=999)):
        client = FakeClient(
            json.dumps(
                {
                    **json.loads(GROCERY.fake_output()),
                    "category_id": str(key),
                    "items": [
                        {
                            "item_index": 0,
                            "category_id": str(key),
                            "concept_key": None,
                            "display_name": None,
                        }
                    ],
                }
            )
        )
        result = run(client)
        assert result.proposal.allocations[0].category_id is None
        assert result.proposal.items[0].category_id is None
        assert "unknown_category" in result.proposal.review_reasons


def test_text_round_trips_category_and_payment_labels() -> None:
    from test_text_grounding import wire

    from app.proposals.semantic_contracts import ContextPaymentMethod

    key = UUID(int=444)
    context = CONTEXT.model_copy(
        update={
            "payment_methods": [ContextPaymentMethod(id=key, label="Cash")],
        }
    )
    client = FakeClient()
    original = client.generate_content

    async def respond(**kwargs: Any) -> Any:
        payload = json.loads(kwargs["contents"].parts[1].text.splitlines()[1])
        client.payload = wire(
            category_id=payload["categories"][0]["id"],
            payment_method_id=payload["payment_methods"][0]["id"],
        )
        return await original(**kwargs)

    client.aio.models.generate_content = respond
    result = run(
        client, extraction=None, raw_user_input="paid $4 cash today", context=context
    )
    assert result.proposal.transaction.payment_method_id == key
    assert result.proposal.allocations[0].category_id == CONTEXT.categories[0].id
    assert result.prompt_version == "gemini-text-v2"
    assert str(key) not in str(client.calls[0]["contents"])


def test_opaque_labels_are_fresh_and_all_memory_references_round_trip() -> None:
    from decimal import Decimal

    from app.proposals.prompt_context import prompt_context
    from app.proposals.semantic_contracts import (
        ContextItemMapping,
        ContextMerchantCategory,
        ContextPreference,
        MerchantHistoryEntry,
        PersonalizationContext,
    )

    key = CONTEXT.categories[0].id
    context = CONTEXT.model_copy(
        update={
            "merchant_history": [
                MerchantHistoryEntry(
                    occurred_on=CONTEXT.today,
                    direction="outflow",
                    transaction_kind="purchase",
                    payment_method_id=UUID(int=888),
                    allocation_category_ids=[key, UUID(int=999)],
                )
            ],
            "personalization": PersonalizationContext(
                item_mappings=[
                    ContextItemMapping(
                        descriptor="cream",
                        category_id=key,
                        observation_count=2,
                        confidence=Decimal("0.6667"),
                    )
                ],
                merchant_profile=[
                    ContextMerchantCategory(
                        category_id=key, category_name="Food", share=Decimal(1)
                    )
                ],
                preferences=[
                    ContextPreference(
                        concept_key="skincare", category_id=key, source="user"
                    )
                ],
            ),
        }
    )
    payload, categories, _ = prompt_context(context)
    second, _, _ = prompt_context(context)
    label = payload["categories"][0]["id"]
    assert categories[UUID(label)] == key
    assert second["categories"][0]["id"] != label
    for entries in payload["personalization"].values():
        assert entries[0]["category_id"] == label
    assert payload["merchant_history"][0]["allocation_category_ids"] == [label, None]
    assert payload["merchant_history"][0]["payment_method_id"] is None
    assert str(key) not in json.dumps(payload)


def test_character_cap_trims_escaped_unicode_and_keeps_user_preferences() -> None:
    from decimal import Decimal

    from app.proposals.prompt_context import prompt_context
    from app.proposals.semantic_contracts import (
        ContextItemMapping,
        ContextPreference,
        PersonalizationContext,
    )

    key = CONTEXT.categories[0].id
    context = CONTEXT.model_copy(
        update={
            "personalization": PersonalizationContext(
                item_mappings=[
                    ContextItemMapping(
                        descriptor="界" * 256,
                        category_id=key,
                        observation_count=2,
                        confidence=Decimal("0.6667"),
                    )
                    for _ in range(20)
                ],
                preferences=[
                    ContextPreference(
                        concept_key=f"skin{i}",
                        category_id=key,
                        source="user" if i == 0 else "learned",
                    )
                    for i in range(20)
                ],
            )
        }
    )
    payload, _, _ = prompt_context(context)
    personal = payload["personalization"]
    assert len(json.dumps(personal, ensure_ascii=True)) <= 16384
    assert len(personal["item_mappings"]) < 20
    assert personal["preferences"][0]["source"] == "user"
    assert len(context.personalization.item_mappings) == 20


def test_candidate_concepts_are_bounded_exact_normalized_phrases() -> None:
    from app.proposals.personalization import candidate_concepts

    assert {"dog food", "skincare"} <= candidate_concepts(["ＤＯＧ food", "SKINCARE"])
    assert "skin" not in candidate_concepts(["skincare"])
    assert 0 < len(candidate_concepts([f"item {i} end" for i in range(500)])) <= 500
    assert candidate_concepts(["x" * 1024]) == set()


def test_repeated_descriptors_have_bounded_candidate_work(monkeypatch: Any) -> None:
    from app.category_preferences.contracts import normalize_concept
    from app.proposals import personalization

    original = normalize_concept
    calls = 0

    def count(value: str) -> str:
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(personalization, "normalize_concept", count)
    personalization.candidate_concepts(["a " * 512] * 500)
    assert calls <= 500
