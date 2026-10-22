"""Exercise the opt-in harness with a fake client; never call Google."""

import asyncio
import json
from typing import Any

import pytest
from semantic_eval.cases import CONTEXT, load_cases, passes
from test_gemini_extraction import FakeClient, no_google_network
from test_gemini_semantic import GROCERY, provider, run

from scripts import eval_semantic

__all__ = ["no_google_network"]


@pytest.mark.parametrize("valid", [True, False])
def test_harness_prints_case_result_and_known_tokens_without_private_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], valid: bool
) -> None:
    client = FakeClient(GROCERY.fake_output() if valid else "PRIVATE invalid")
    monkeypatch.setattr(eval_semantic, "load_cases", lambda: [GROCERY])
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")

    def make_provider(**kwargs: Any) -> Any:
        assert kwargs == {"api_key": "synthetic-key", "model": "gemini-4-argon"}
        return provider(client)

    monkeypatch.setattr(eval_semantic, "GeminiSemanticProvider", make_provider)
    assert asyncio.run(eval_semantic.evaluate("gemini-4-argon")) == (0 if valid else 1)
    output = capsys.readouterr().out
    assert "grocery" in output and ("PASS" if valid else "FAIL") in output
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
