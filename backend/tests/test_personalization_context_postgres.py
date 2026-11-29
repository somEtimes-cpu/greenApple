"""Two-ledger privacy, bounded retrieval and deterministic publication policy."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import pytest
from google import genai
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session
from test_category_preferences_postgres import category
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_gemini_extraction import FakeClient
from test_proposal_validation import TODAY, allocation, candidate

from app.auth.ledger import LedgerAccess, LedgerNotFound
from app.category_preferences.application import apply_category_preferences
from app.merchants.items import learn_confirmed_items
from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import (
    Category,
    LedgerMembership,
    MerchantItemMapping,
    Transaction,
    TransactionAllocation,
    UserCategoryPreference,
)
from app.proposals.context import build_interpretation_context
from app.proposals.gemini import GeminiSemanticProvider
from app.proposals.semantic import interpret
from app.proposals.semantic_contracts import (
    InterpretationContext,
    ProposedItem,
)
from app.proposals.validation import ProposalReferences

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]
NOW = datetime(2026, 11, 1, tzinfo=UTC)


def seed(
    setup: UploadSetup,
    access: LedgerAccess,
    *,
    name: str,
    count: int = 2,
    descriptor: str = "skincare",
    source: str = "user",
    with_preference: bool = True,
) -> UUID:
    key = category(setup, name, ledger=access.ledger_id)
    with setup.engine.begin() as conn:
        merchant_id, _ = get_or_create_merchant_for_ledger(
            connection=conn, ledger_id=access.ledger_id, display_name="Same Merchant"
        )
        assert merchant_id is not None
        learn_confirmed_items(
            connection=conn,
            access=access,
            merchant_id=merchant_id,
            observations=[(descriptor, key)] * count,
        )
        if with_preference:
            conn.execute(
                insert(UserCategoryPreference).values(
                    id=uuid4(),
                    ledger_id=access.ledger_id,
                    concept_key=descriptor,
                    preferred_category_id=key,
                    source=source,
                    confidence=Decimal("1"),
                    observation_count=count,
                    created_by_user_id=access.user_id if source == "user" else None,
                )
            )
        txn = uuid4()
        conn.execute(
            insert(Transaction).values(
                id=txn,
                ledger_id=access.ledger_id,
                created_by_user_id=access.user_id,
                merchant_id=merchant_id,
                merchant_display_name="Same Merchant",
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("9.8765"),
                currency="USD",
                occurred_on=TODAY,
            )
        )
        conn.execute(
            insert(TransactionAllocation).values(
                id=uuid4(),
                ledger_id=access.ledger_id,
                transaction_id=txn,
                category_id=key,
                amount=Decimal("9.8765"),
                source="user",
            )
        )
    return key


def build(setup: UploadSetup, **kwargs: Any) -> InterpretationContext:
    with Session(setup.engine) as session:
        return build_interpretation_context(
            session,
            access=kwargs.pop("access", setup.access),
            now=NOW,
            merchant_hint=kwargs.pop("merchant_hint", " ＳＡＭＥ   Merchant "),
            item_descriptions=kwargs.pop("item_descriptions", ["SKINCARE"]),
            **kwargs,
        )


def call_context(context: InterpretationContext) -> tuple[FakeClient, Any]:
    client = FakeClient(
        json.dumps(
            dict(
                direction="outflow",
                transaction_kind="purchase",
                occurred_on=None,
                category_id=None,
                overall_confidence="0.7",
                review_reasons=[],
                items=[],
            )
        )
    )
    provider = GeminiSemanticProvider(
        api_key="synthetic-key",
        model="gemini-4-argon",
        client=cast(genai.Client, client),
    )
    result = asyncio.run(interpret(provider, extraction=None, context=context))
    return client, result


@pytest.mark.parametrize("role", ["owner", "viewer", "editor"])
def test_two_ledgers_prompt_contains_only_authorized_memory(
    upload_setup: UploadSetup,
    role: Literal["owner", "editor", "viewer"],
) -> None:
    setup = upload_setup
    own = seed(setup, setup.access, name="A private category")
    other = seed(setup, setup.other, name="B private category")
    learned = seed(
        setup, setup.access, name="A learned", descriptor="dog food", source="learned"
    )
    access = setup.access
    if role != "owner":
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=setup.other.user_id,
                    role=role,
                )
            )
        access = LedgerAccess(
            user_id=setup.other.user_id, ledger_id=setup.access.ledger_id, role=role
        )
    context = build(setup, access=access, item_descriptions=["SKINCARE", "dog food"])
    assert {entry.category_id for entry in context.personalization.item_mappings} == {
        own,
        learned,
    }
    assert {entry.source for entry in context.personalization.preferences} == {
        "user",
        "learned",
    }
    client, result = call_context(context)
    prompt = str(client.calls[0]["contents"])
    assert "A private category" in prompt and "A learned" in prompt
    assert "B private category" not in prompt
    with setup.engine.connect() as conn:
        identifiers = [
            *conn.scalars(select(MerchantItemMapping.id)),
            *conn.scalars(select(UserCategoryPreference.id)),
        ]
    for key in (
        own,
        other,
        learned,
        setup.access.ledger_id,
        setup.other.ledger_id,
        *identifiers,
    ):
        assert str(key) not in prompt
    assert "9.8765" not in prompt
    assert result.personalization_sources.model_dump() == dict(
        item_mappings=2,
        merchant_profile=2,
        user_preferences=1,
        learned_preferences=1,
    )


@pytest.mark.parametrize("hint", [None, "absent", " ", "x" * 256])
def test_no_merchant_match_and_exact_descriptor_only(
    upload_setup: UploadSetup, hint: str | None
) -> None:
    setup = upload_setup
    seed(setup, setup.access, name="A private category")
    context = build(setup, merchant_hint=hint)
    assert context.personalization.item_mappings == []
    assert context.personalization.merchant_profile == []
    assert len(context.personalization.preferences) == 1
    assert build(setup, item_descriptions=["skin"]).personalization.item_mappings == []
    assert build(setup, item_descriptions=["skin"]).personalization.preferences == []


def test_revoked_membership_rejected(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    seed(setup, setup.access, name="A private category")
    with setup.engine.begin() as conn:
        conn.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id
            )
        )
    with pytest.raises(LedgerNotFound):
        build(setup)


def test_counts_caps_priority_and_profile_denominator(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    for index in range(25):
        seed(
            setup,
            setup.access,
            name=f"Category {index:02}",
            descriptor=f"item{index}",
            source="user" if index == 24 else "learned",
        )
    context = build(setup, item_descriptions=[f"item{i}" for i in range(25)])
    personal = context.personalization
    assert len(personal.item_mappings) == len(personal.preferences) == 20
    assert personal.preferences[0].concept_key == "item24"
    assert len(personal.merchant_profile) == 5
    assert sum(row.share for row in personal.merchant_profile) == Decimal("0.2")
    client, _ = call_context(context)
    wire = json.loads(client.calls[0]["contents"].parts[1].text.splitlines()[1])
    assert len(json.dumps(wire["personalization"])) <= 16384


@pytest.mark.parametrize(
    "count,confidence,user_rule,source,expected",
    [
        (2, "0.6667", True, "user", "rule"),
        (2, "0.6667", True, "learned", "mapping"),
        (2, "0.6667", False, "user", "mapping"),
        (1, "0.9999", False, "user", "model"),
        (3, "0.6666", False, "user", "model"),
        (1, "0.5000", True, "learned", "rule"),
    ],
)
def test_override_order_and_threshold(
    upload_setup: UploadSetup,
    count: int,
    confidence: str,
    user_rule: bool,
    source: str,
    expected: str,
) -> None:
    setup = upload_setup
    mapping = seed(
        setup, setup.access, name="Mapping", count=count, with_preference=False
    )
    model, rule = category(setup, "Model"), category(setup, "Rule")
    with setup.engine.begin() as conn:
        conn.execute(
            update(MerchantItemMapping)
            .where(
                MerchantItemMapping.ledger_id == setup.access.ledger_id,
            )
            .values(confidence=Decimal(confidence))
        )
        if user_rule:
            conn.execute(
                insert(UserCategoryPreference).values(
                    id=uuid4(),
                    ledger_id=setup.access.ledger_id,
                    concept_key="skincare",
                    preferred_category_id=rule,
                    source=source,
                    confidence=Decimal(1),
                    observation_count=3,
                    created_by_user_id=setup.access.user_id
                    if source == "user"
                    else None,
                )
            )
    value = candidate("0.3000", [allocation(model, "0.3000")])
    value = value.model_copy(
        update={
            "transaction": value.transaction.model_copy(
                update={"merchant_display_name": "SAME MERCHANT"}
            ),
            "items": [
                ProposedItem(
                    description="ＳＫＩＮＣＡＲＥ",
                    concept_key="skincare",
                    category_id=model,
                    total_amount=Decimal("0.3000"),
                    confidence=Decimal(1),
                )
            ],
        }
    )
    with setup.engine.connect() as conn:
        actual = apply_category_preferences(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=ProposalReferences(
                dict.fromkeys([mapping, model, rule], "outflow"), None, ()
            ),
        )
    winner = {"rule": rule, "mapping": mapping, "model": model}[expected]
    assert actual.items[0].category_id == actual.allocations[0].category_id == winner
    assert actual.allocations[0].amount == Decimal("0.3000")


@pytest.mark.parametrize("amount", [None, "0.2999", "0.3000", "0.3001", "0"])
def test_mapping_rebuild_requires_exact_reconciliation(
    upload_setup: UploadSetup, amount: str | None
) -> None:
    setup = upload_setup
    mapping = seed(
        setup,
        setup.access,
        name="Mapping",
        descriptor="x" * 1024,
        with_preference=False,
    )
    model = category(setup, "Model")
    value = candidate("0.3000", [allocation(model, "0.3000")])
    value = value.model_copy(
        update={
            "transaction": value.transaction.model_copy(
                update={"merchant_display_name": "Same Merchant"}
            ),
            "items": [
                ProposedItem(
                    description="x" * 1024,
                    category_id=model,
                    total_amount=Decimal(amount) if amount else None,
                    confidence=Decimal(1),
                )
            ],
        }
    )
    with setup.engine.connect() as conn:
        actual = apply_category_preferences(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=ProposalReferences(
                dict.fromkeys([mapping, model], "outflow"), None, ()
            ),
        )
    assert actual.items[0].category_id == mapping
    assert actual.allocations[0].category_id == (
        mapping if amount == "0.3000" else model
    )
    assert (
        build(setup, item_descriptions=["x" * 1024]).personalization.item_mappings == []
    )


@pytest.mark.parametrize("invalid", ["foreign", "inactive", "direction"])
def test_mapping_override_rejects_ineligible_target(
    upload_setup: UploadSetup, invalid: str
) -> None:
    setup = upload_setup
    key = seed(
        setup,
        setup.other if invalid == "foreign" else setup.access,
        name="Mapping",
        with_preference=False,
    )
    model = category(setup, "Model")
    if invalid == "inactive":
        with setup.engine.begin() as conn:
            conn.execute(
                update(Category).where(Category.id == key).values(is_active=False)
            )
    value = candidate("1", [allocation(model, "1")])
    value = value.model_copy(
        update={
            "transaction": value.transaction.model_copy(
                update={"merchant_display_name": "Same Merchant"}
            ),
            "items": [
                ProposedItem(
                    description="skincare",
                    total_amount=Decimal(1),
                    category_id=model,
                    confidence=Decimal(1),
                )
            ],
        }
    )
    with setup.engine.connect() as conn:
        actual = apply_category_preferences(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=ProposalReferences(
                {
                    model: "outflow",
                    key: "inflow" if invalid == "direction" else "outflow",
                },
                None,
                (),
            ),
        )
    assert actual.items[0].category_id == model


def test_inapplicable_user_rule_does_not_suppress_eligible_mapping(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    mapped = seed(setup, setup.access, name="Mapping", with_preference=False)
    rule = category(setup, "Expense-only rule")
    with setup.engine.begin() as conn:
        conn.execute(
            update(Category)
            .where(Category.id == mapped)
            .values(direction_scope="inflow")
        )
        conn.execute(
            insert(UserCategoryPreference).values(
                id=uuid4(),
                ledger_id=setup.access.ledger_id,
                concept_key="skincare",
                preferred_category_id=rule,
                source="user",
                confidence=Decimal(1),
                observation_count=1,
                created_by_user_id=setup.access.user_id,
            )
        )
    value = candidate("1", [allocation(None, "1")])
    value = value.model_copy(
        update={
            "transaction": value.transaction.model_copy(
                update={
                    "merchant_display_name": "Same Merchant",
                    "direction": "inflow",
                    "transaction_kind": "refund",
                }
            ),
            "items": [
                ProposedItem(
                    description="skincare",
                    concept_key="skincare",
                    total_amount=Decimal(1),
                    confidence=Decimal(1),
                )
            ],
        }
    )
    with setup.engine.connect() as conn:
        actual = apply_category_preferences(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=ProposalReferences({mapped: "inflow", rule: "outflow"}, None, ()),
        )
    assert actual.items[0].category_id == mapped


@pytest.mark.parametrize("change", ["replace", "delete"])
def test_publication_rereads_mapping_and_persists_context_counts(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    from app.extraction.contracts import DocumentExtraction
    from app.jobs import evidence
    from app.models import TransactionProposal

    case = extraction_setup
    setup = case.upload
    old = seed(setup, setup.access, name="Old mapping", with_preference=False)
    fresh, model = category(setup, "Fresh mapping"), category(setup, "Model")
    assert case.result.merchant_raw and case.result.total
    extraction = case.result.model_copy(
        update={
            "merchant_raw": case.result.merchant_raw.model_copy(
                update={"value": "Same Merchant"}
            ),
            "items": [
                case.result.items[0].model_copy(
                    update={
                        "raw_description": "skincare",
                        "total_amount": case.result.total.value.amount,
                    }
                )
            ],
        }
    )

    async def extract(**kwargs: Any) -> DocumentExtraction:
        return extraction

    monkeypatch.setattr(case.provider, "extract", extract)
    client = FakeClient()
    original = client.generate_content

    async def respond(**kwargs: Any) -> Any:
        prompt = json.loads(kwargs["contents"].parts[1].text.splitlines()[1])
        assert len(prompt["personalization"]["item_mappings"]) == 1
        chosen = next(
            row["id"] for row in prompt["categories"] if row["name"] == "Model"
        )
        with setup.engine.begin() as conn:
            if change == "replace":
                conn.execute(
                    update(MerchantItemMapping)
                    .where(
                        MerchantItemMapping.ledger_id == setup.access.ledger_id,
                    )
                    .values(preferred_category_id=fresh)
                )
            else:
                conn.execute(
                    delete(MerchantItemMapping).where(
                        MerchantItemMapping.ledger_id == setup.access.ledger_id,
                    )
                )
        client.payload = json.dumps(
            dict(
                direction="outflow",
                transaction_kind="purchase",
                occurred_on=None,
                category_id=chosen,
                overall_confidence="0.7",
                review_reasons=[],
                items=[
                    dict(
                        item_index=0,
                        category_id=chosen,
                        concept_key=None,
                        display_name=None,
                    )
                ],
            )
        )
        return await original(**kwargs)

    client.aio.models.generate_content = respond
    monkeypatch.setattr(
        evidence,
        "create_semantic_provider",
        lambda: GeminiSemanticProvider(
            api_key="synthetic-key",
            model="gemini-4-argon",
            client=cast(genai.Client, client),
        ),
    )
    assert case.run() is None
    with Session(setup.engine) as session:
        row = session.scalars(
            select(TransactionProposal).where(
                TransactionProposal.evidence_bundle_id == case.bundle_id,
            )
        ).one()
        assert row.prompt_version == "gemini-semantic-v6"
        assert row.raw_model_output is not None
        assert row.raw_model_output == {
            "response": json.loads(client.payload),
            "personalization_sources": dict(
                item_mappings=1,
                merchant_profile=1,
                user_preferences=0,
                learned_preferences=0,
            ),
        }
        winner = str(fresh if change == "replace" else model)
        assert row.normalized_candidate["items"][0]["category_id"] == winner
        assert row.normalized_candidate["allocations"][0]["category_id"] == winner
        assert row.normalized_candidate["transaction"]["amount"] == str(
            case.result.total.value.amount
        )
        assert row.normalized_candidate["needs_review"] is True
        assert row.normalized_candidate["items"][0]["category_id"] != str(old)
        assert (
            row.normalized_candidate["items"][0]["sources"]
            == extraction.items[0].model_dump(mode="json")["sources"]
        )


def test_text_flow_receives_preferences_and_persists_counts(
    upload_setup: UploadSetup,
) -> None:
    from test_text_grounding import wire

    from app.models import TransactionProposal

    setup = upload_setup
    seed(setup, setup.access, name="My health category")
    client = FakeClient(wire())
    setup.app.state.semantic_provider = GeminiSemanticProvider(
        api_key="synthetic-key",
        model="gemini-4-argon",
        client=cast(genai.Client, client),
    )
    response = setup.client.post(
        f"/api/v1/ledgers/{setup.access.ledger_id}/proposals",
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.access.user_id))
        },
        json={"text": "paid $4 for skincare today"},
    )
    assert response.status_code == 201, response.text
    context = json.loads(client.calls[0]["contents"].parts[1].text.splitlines()[1])
    assert context["personalization"]["preferences"][0]["concept_key"] == "skincare"
    assert context["personalization"]["merchant_profile"] == []
    with Session(setup.engine) as session:
        row = session.get(TransactionProposal, UUID(response.json()["id"]))
        assert row is not None and row.raw_model_output is not None
        assert row.raw_model_output["personalization_sources"]["user_preferences"] == 1
        assert row.prompt_version == "gemini-text-v2"
    assert "personalization" not in response.text
