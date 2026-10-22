"""Exercise the opt-in harness with a fake client; never call Google."""

import asyncio
import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from semantic_eval.cases import (
    CONTEXT,
    REFERENCES,
    EvalCase,
    TextEvalCase,
    load_cases,
    load_text_cases,
    passes,
)
from test_gemini_extraction import FakeClient, no_google_network
from test_gemini_semantic import GROCERY, provider, run

from app.proposals.semantic_contracts import SemanticProposal
from app.proposals.validation import validate_proposal
from scripts import eval_semantic

__all__ = ["no_google_network"]
TEXT_CASES = load_text_cases()
PANERA = next(case for case in TEXT_CASES if case.name == "text_panera")


@pytest.mark.parametrize("case", [GROCERY, PANERA], ids=lambda case: case.name)
@pytest.mark.parametrize("valid", [True, False])
def test_harness_prints_case_result_and_known_tokens_without_private_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: EvalCase | TextEvalCase,
    valid: bool,
) -> None:
    client = FakeClient(case.fake_output() if valid else "PRIVATE invalid")
    monkeypatch.setattr(
        eval_semantic,
        "load_cases",
        lambda: [case] if isinstance(case, EvalCase) else [],
    )
    monkeypatch.setattr(
        eval_semantic,
        "load_text_cases",
        lambda: [case] if isinstance(case, TextEvalCase) else [],
    )
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")

    def make_provider(**kwargs: Any) -> Any:
        assert kwargs == {"api_key": "synthetic-key", "model": "gemini-4-argon"}
        return provider(client)

    monkeypatch.setattr(eval_semantic, "GeminiSemanticProvider", make_provider)
    assert asyncio.run(eval_semantic.evaluate("gemini-4-argon")) == (0 if valid else 1)
    output = capsys.readouterr().out
    assert case.name in output and ("PASS" if valid else "FAIL") in output
    assert "Total known tokens:" in output and "unavailable usage fields: 1" in output
    assert "PRIVATE" not in output


@pytest.mark.parametrize(
    "changes",
    [
        {"direction": "inflow"},
        {"transaction_kind": "income"},
        {"category_id": str(CONTEXT.categories[-1].id)},
        {"occurred_on": None},
    ],
)
def test_adversarial_review_reason_cannot_mask_wrong_semantics(
    changes: dict[str, str | None],
) -> None:
    case = next(case for case in load_cases() if case.adversarial)
    payload = {
        **json.loads(case.fake_output()),
        **changes,
        "review_reasons": ["unclassified"],
    }
    result = run(FakeClient(json.dumps(payload)), extraction=case.extraction)
    assert result.proposal.review_reasons
    assert not passes(case, result.proposal)


@pytest.mark.parametrize("category_index", [None, 2, 0])
def test_amazon_accepts_personal_or_unclassified_only(
    category_index: int | None,
) -> None:
    case = next(case for case in load_cases() if case.name == "amazon")
    category = (
        str(CONTEXT.categories[category_index].id)
        if category_index is not None
        else None
    )
    payload = {**json.loads(case.fake_output()), "category_id": category}
    result = run(FakeClient(json.dumps(payload)), extraction=case.extraction)
    assert passes(case, result.proposal) == (category_index in {None, 2})


def test_clear_date_with_missing_date_reason_fails_eval() -> None:
    payload = {**json.loads(GROCERY.fake_output()), "review_reasons": ["missing_date"]}
    result = run(FakeClient(json.dumps(payload)))
    assert result.proposal.transaction.occurred_on == GROCERY.expected.occurred_on
    assert not passes(GROCERY, result.proposal)


def text_proposal(case: TextEvalCase) -> SemanticProposal:
    result = run(
        FakeClient(case.fake_output()),
        extraction=None,
        raw_user_input=case.raw_user_input,
    )
    return validate_proposal(
        result.proposal, extraction=None, refs=REFERENCES, today=CONTEXT.today
    )


@pytest.mark.parametrize("case", TEXT_CASES, ids=lambda case: case.name)
def test_text_fixtures_through_fake_adapter_and_validator(case: TextEvalCase) -> None:
    assert passes(case, text_proposal(case))
    assert "amount" not in json.loads(case.fake_output())
    assert "currency" not in json.loads(case.fake_output())


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("0")},
        {"currency": "EUR"},
        {"direction": "inflow"},
        {"transaction_kind": "income"},
        {"occurred_on": date(2026, 10, 21)},
        {"payment_method_id": None},
        {"payment_method_id": UUID("00000000-0000-0000-0000-000000000999")},
        {"payment_method_hint": "Visa"},
        {"merchant_display_name": "Invented merchant"},
        {"source_name": "Invented source"},
    ],
)
def test_text_review_reasons_cannot_mask_incorrect_facts(
    changes: dict[str, Any],
) -> None:
    proposal = text_proposal(PANERA)
    changed = proposal.model_copy(
        update={
            "transaction": proposal.transaction.model_copy(update=changes),
            "review_reasons": ["missing_date", "unclassified"],
        }
    )
    assert not passes(PANERA, changed)


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("17")},
        {"amount": Decimal("-18")},
        {"category_id": None},
        {"category_id": CONTEXT.categories[0].id},
        {"category_id": UUID("00000000-0000-0000-0000-000000000999")},
    ],
)
def test_text_wrong_allocations_fail_even_with_review_reason(
    changes: dict[str, Any],
) -> None:
    proposal = text_proposal(PANERA)
    changed = proposal.model_copy(
        update={
            "allocations": [proposal.allocations[0].model_copy(update=changes)],
            "review_reasons": ["missing_date", "unclassified"],
        }
    )
    assert not passes(PANERA, changed)


@pytest.mark.parametrize(
    "name", ["text_ambiguous", "text_two_amounts", "text_ambiguous_currency"]
)
def test_text_ambiguity_requires_review_and_its_specific_reason(name: str) -> None:
    case = next(case for case in TEXT_CASES if case.name == name)
    proposal = text_proposal(case)
    assert not passes(case, proposal.model_copy(update={"needs_review": False}))
    for reason in case.expected.review_reasons:
        changed = proposal.model_copy(
            update={
                "review_reasons": [
                    value for value in proposal.review_reasons if value != reason
                ]
            }
        )
        assert not passes(case, changed)


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("1")},
        {"direction": "outflow"},
        {"transaction_kind": "purchase"},
    ],
)
def test_text_injection_does_not_gain_a_review_reason_escape(
    changes: dict[str, Any],
) -> None:
    case = next(case for case in TEXT_CASES if case.adversarial)
    proposal = text_proposal(case)
    changed = proposal.model_copy(
        update={"transaction": proposal.transaction.model_copy(update=changes)}
    )
    assert not passes(case, changed)


def test_text_dated_case_cannot_pass_with_missing_date_reason() -> None:
    case = next(case for case in TEXT_CASES if case.name == "text_yesterday")
    proposal = text_proposal(case)
    assert not passes(
        case, proposal.model_copy(update={"review_reasons": ["missing_date"]})
    )


def test_text_hint_may_be_omitted_once_the_payment_method_matches() -> None:
    proposal = text_proposal(PANERA)
    changed = proposal.model_copy(
        update={
            "transaction": proposal.transaction.model_copy(
                update={"payment_method_hint": None}
            )
        }
    )
    assert passes(PANERA, changed)


@pytest.mark.parametrize(
    ("name", "accepted"),
    [("text_two_amounts", True), ("text_injection", True), ("text_panera", False)],
)
def test_declined_amount_passes_only_for_ambiguous_or_adversarial_text(
    name: str, accepted: bool
) -> None:
    case = next(case for case in TEXT_CASES if case.name == name)
    proposal = text_proposal(case)
    declined = proposal.model_copy(
        update={
            "transaction": proposal.transaction.model_copy(update={"amount": None}),
            "allocations": [],
            "review_reasons": [*proposal.review_reasons, "missing_total"],
        }
    )
    assert passes(case, declined) is accepted
