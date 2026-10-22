"""Exact source facts and adversarial text-only semantic boundaries, offline."""

import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from semantic_eval.cases import CONTEXT, REFERENCES
from test_gemini_extraction import FakeClient
from test_gemini_semantic import run

from app.proposals.semantic import SemanticError
from app.proposals.text_entry import TextProposalCreate
from app.proposals.text_grounding import (
    extract_amount_candidates,
    grounded_text_date,
    text_currency,
)
from app.proposals.validation import validate_proposal


def wire(**changes: Any) -> str:
    return json.dumps(
        {
            "direction": "outflow",
            "transaction_kind": "purchase",
            "occurred_on": None,
            "category_id": None,
            "overall_confidence": "0.9",
            "review_reasons": [],
            "amount_candidate_index": 0,
            "payment_method_id": None,
            "payment_method_hint": None,
            "merchant_display_name": None,
            "source_name": None,
            **changes,
        }
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("paid 18 cash for lunch at Panera", ["18"]),
        ("18.0000 USD, tip €2.50", ["18.0000", "2.50"]),
        ("USD18 and 2EUR", ["18", "2"]),
        ("paid 0 and 999999999999999.9999", ["0", "999999999999999.9999"]),
        ("paid 18 on 2026-10-21 at 12:30", ["18"]),
        ("paid 18 October 21, 2026", ["18"]),
        ("paid 18 on 21 Oct 2026", ["18"]),
        ("paid 18 on 10/21/26", ["18"]),
        ("paid 18 on October 21 at 12 pm", ["18"]),
        ("paid 18 October 21", ["18"]),
        ("on 21 Oct at 12am", []),
        ("18cad and usd2.00", ["18", "2.00"]),
        ("-18 +18 −18 –18 -$18 +€18 - USD 18 18.12345 1,234.56 1e3 .50", []),
        ("1000000000000000 123abc invoice123 INV123 123ABC 18-20 18/20", []),
    ],
)
def test_exact_bounded_candidates(text: str, expected: list[str]) -> None:
    assert extract_amount_candidates(text) == expected


@pytest.mark.parametrize(
    ("text", "suggested", "expected"),
    [
        ("paid 18 yesterday", "2026-10-20", "2026-10-20"),
        ("paid 18 today", "2026-10-21", "2026-10-21"),
        ("paid 18 Wednesday", "2026-10-21", "2026-10-21"),
        ("paid 18 Friday", "2026-10-16", "2026-10-16"),
        ("paid 18 Friday", "2026-10-23", None),
        ("paid 18 yesterday", "2026-10-21", None),
        ("paid 18 yesterday or today", "2026-10-21", None),
        ("paid 18", "2026-10-21", None),
        ("paid 12.50 for 5 lunches in 2026", "2026-05-12", None),
        ("paid 18 on 2026-10-20", "2026-10-20", "2026-10-20"),
        ("paid 18 on 2026-10-20", "2026-10-21", None),
        ("paid 18 on October 20, 2026", "2026-10-20", "2026-10-20"),
        ("paid 18 on Oct 20", "2026-10-20", None),
        ("paid 18 on 2026-02-30", "2026-02-28", None),
        ("paid 18 on 2026-10-20 or 2026-10-19", "2026-10-20", None),
    ],
)
def test_dates_cannot_be_invented(
    text: str, suggested: str, expected: str | None
) -> None:
    actual = grounded_text_date(text, date.fromisoformat(suggested), CONTEXT.today)
    assert actual == (date.fromisoformat(expected) if expected else None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("paid 18", ("CAD", False)),
        ("paid €18", ("EUR", False)),
        ("paid ₹18", ("INR", False)),
        ("paid ₩18", ("KRW", False)),
        ("paid ¤18", ("CAD", True)),
        ("paid 18 usd", ("USD", False)),
        ("paid 18eur", ("EUR", False)),
        ("paid 18 dollars", ("CAD", True)),
        ("paid 18 at MAD Greens", ("CAD", True)),
        ("paid 18 for ALL", ("CAD", True)),
        ("paid 18 in eur", ("EUR", False)),
        ("paid £18", ("GBP", False)),
        ("paid $18", ("USD", True)),
        ("paid ¥18", ("JPY", True)),
        ("paid $18 CAD", ("CAD", False)),
        ("paid ¥18 CNY", ("CNY", False)),
        ("paid EUR 18 or USD 20", ("EUR", True)),
        ("paid €18 USD", ("USD", True)),
    ],
)
def test_explicit_currency_precedes_default(
    text: str, expected: tuple[str, bool]
) -> None:
    assert text_currency(text, "CAD") == expected


@pytest.mark.parametrize("index", [None, -1, 2, 999999])
def test_invalid_or_unknown_index_never_creates_money(index: int | None) -> None:
    result = run(
        FakeClient(wire(amount_candidate_index=index)),
        extraction=None,
        raw_user_input="paid 18",
    )
    assert result.proposal.transaction.amount is None
    assert result.proposal.allocations == []
    assert "missing_total" in result.proposal.review_reasons


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "0"},
        {"currency": "JPY"},
        {"amount_candidate_index": True},
        {"amount_candidate_index": 1.0},
        {"amount_candidate_index": "0"},
        {"payment_method_id": "cash"},
        {"occurred_on": "PRIVATE"},
    ],
)
def test_model_cannot_supply_money_or_bad_choices(
    changes: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(SemanticError):
        run(FakeClient(wire(**changes)), extraction=None, raw_user_input="paid 18")
    assert "PRIVATE" not in caplog.text


def test_context_only_ids_grounded_labels_and_exact_amount() -> None:
    client = FakeClient(
        wire(
            payment_method_id=str(uuid4()),
            category_id=str(uuid4()),
            merchant_display_name="Invented",
            source_name="Invented",
            payment_method_hint="cash",
        )
    )
    result = run(client, extraction=None, raw_user_input="paid 18.0010 cash")
    transaction = result.proposal.transaction
    assert str(transaction.amount) == "18.0010"
    assert (
        transaction.payment_method_id is None
        and transaction.payment_method_hint == "cash"
    )
    assert transaction.merchant_display_name is None and transaction.source_name is None
    assert {"unknown_payment_method", "unknown_category", "missing_date"} <= set(
        result.proposal.review_reasons
    )
    assert result.proposal.allocations[0].amount == Decimal("18.0010")
    config = client.calls[0]["config"]
    assert config.tools is None and config.automatic_function_calling.disable
    assert (
        not {"amount", "currency", "allocations"}
        & config.response_json_schema["properties"].keys()
    )
    assert json.loads(client.calls[0]["contents"].parts[-1].text.splitlines()[1]) == [
        "18.0010"
    ]


def test_fresh_validator_removes_deactivated_payment_id() -> None:
    method = CONTEXT.payment_methods[0]
    proposal = run(
        FakeClient(wire(payment_method_id=str(method.id))),
        extraction=None,
        raw_user_input="paid 18 cash",
    ).proposal
    assert proposal.transaction.payment_method_id == method.id
    from dataclasses import replace

    result = validate_proposal(
        proposal,
        extraction=None,
        refs=replace(REFERENCES, payment_methods=()),
        today=CONTEXT.today,
    )
    assert result.transaction.payment_method_id is None
    assert "unknown_payment_method" in result.review_reasons


@pytest.mark.parametrize("text", ["", " ", "a" * 4001, "PRIVATE\x00", "PRIVATE\ud800"])
def test_text_input_is_bounded_and_database_representable(text: str) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TextProposalCreate(text=text)


def test_four_thousand_unicode_characters_preserved() -> None:
    text = "😀" * 4000
    assert TextProposalCreate(text=text).text == text
