"""Fake Gemini calls through extraction, worker retries, scoped publication and HTTP."""

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from google.genai import errors, types
from ocr_fixtures import FILE_ID
from rq import Retry
from semantic_eval.cases import CONTEXT, REFERENCES, EvalCase, load_cases, passes
from sqlalchemy import insert
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import (
    ExtractionSetup,
    assert_state,
    extraction_setup,
)
from test_gemini_extraction import FakeClient
from test_gemini_semantic import GROCERY, provider
from test_proposal_pipeline_postgres import next_run, rows, stage_extraction

from app.extraction.contracts import DocumentExtraction
from app.jobs import evidence
from app.models import Category, EvidenceBundle
from app.models import EvidenceBundleStatus as S
from app.proposals.gemini import PROMPT_VERSION
from app.proposals.semantic_contracts import SemanticProposal
from app.proposals.service import ProposalNotFound, get_proposal_for_ledger

__all__ = ["job_runtime", "upload_setup", "extraction_setup"]


@pytest.mark.parametrize("fixture", load_cases(), ids=lambda case: case.name)
def test_eval_set_persists_safe_proposals_and_internal_usage(
    extraction_setup: ExtractionSetup,
    fixture: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = extraction_setup
    assert case.result.total
    actual_file = case.result.total.sources[0]
    extraction = DocumentExtraction.model_validate_json(
        fixture.extraction.model_dump_json().replace(str(FILE_ID), actual_file)
    )

    async def extract(**kwargs: Any) -> DocumentExtraction:
        return extraction

    monkeypatch.setattr(case.provider, "extract", extract)
    with case.upload.engine.begin() as connection:
        connection.execute(
            insert(Category),
            [
                dict(
                    id=c.id,
                    ledger_id=case.upload.access.ledger_id,
                    name=c.name,
                    direction_scope=REFERENCES.category_scopes[c.id],
                )
                for c in CONTEXT.categories
            ],
        )
    client = FakeClient()
    client.response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                finish_reason=types.FinishReason.STOP,
                content=types.Content(parts=[types.Part(text=fixture.fake_output())]),
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=123, candidates_token_count=25, thoughts_token_count=40
        ),
    )
    monkeypatch.setattr(evidence, "create_semantic_provider", lambda: provider(client))
    assert case.run() is None
    (stored,) = rows(case)
    assert passes(
        fixture,
        SemanticProposal.model_validate_json(json.dumps(stored.normalized_candidate)),
    )
    assert (stored.prompt_tokens, stored.output_tokens, stored.thinking_tokens) == (
        123,
        25,
        40,
    )
    assert stored.prompt_version == PROMPT_VERSION
    assert isinstance(stored.raw_model_output, dict)
    assert stored.raw_model_output["response"] == json.loads(client.payload)
    assert case.run() is None and len(client.calls) == 1
    with Session(case.upload.engine) as session:
        view = get_proposal_for_ledger(
            session=session, access=case.upload.access, proposal_id=stored.id
        )
        assert set(view.model_dump()) == {
            "id",
            "evidence_bundle_id",
            "origin",
            "status",
            "requires_review",
            "overall_confidence",
            "created_at",
            "candidate",
        }
        with pytest.raises(ProposalNotFound):
            get_proposal_for_ledger(
                session=session, access=case.upload.other, proposal_id=stored.id
            )
    assert_state(case, S.REVIEW_REQUIRED)


@pytest.mark.parametrize("recover", [False, True])
@pytest.mark.parametrize("previous", [False, True])
def test_semantic_retries_reuse_extraction_keep_prior_proposal_and_run_fence(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    recover: bool,
    previous: bool,
) -> None:
    case = extraction_setup
    if previous:
        assert case.run() is None
        case = next_run(case)
        stage_extraction(case)
    before = [(row.id, row.status) for row in rows(case)]
    client = FakeClient(
        GROCERY.fake_output(),
        error=errors.APIError(503, {"error": {"message": "PRIVATE"}}),
    )
    monkeypatch.setattr(evidence, "create_semantic_provider", lambda: provider(client))
    stored_id = None
    for attempt in range(3):
        monkeypatch.setattr(
            evidence,
            "get_current_job",
            lambda: SimpleNamespace(number_of_retries=attempt),
        )
        if attempt < 2:
            retry = case.run()
            assert (
                isinstance(retry, Retry)
                and retry.max == 2
                and retry.intervals == [10, 30]
            )
            assert_state(case, S.INTERPRETING)
            assert [(row.id, row.status) for row in rows(case)] == before
            with Session(case.upload.engine) as session:
                bundle = session.get(EvidenceBundle, case.bundle_id)
                assert (
                    bundle
                    and bundle.processing_run_id == case.run_id
                    and bundle.processing_completed_at is None
                )
        elif recover:
            client.error = None
            assert case.run() is None
            assert_state(case, S.REVIEW_REQUIRED)
            assert len(rows(case)) == len(before) + 1
            assert all(
                row.status == "superseded"
                for row in rows(case)
                if row.id in {key for key, _ in before}
            )
        else:
            with pytest.raises(evidence.EvidenceJobFailed, match="^semantic_failed$"):
                case.run()
            assert_state(case, S.FAILED, "semantic_failed")
            assert [(row.id, row.status) for row in rows(case)] == before
        extraction = case.stored()
        assert extraction
        if stored_id is None:
            stored_id = extraction.id
        assert extraction.id == stored_id
    assert len(client.calls) == 3
    assert case.provider.calls == (2 if previous else 1)
    assert "PRIVATE" not in caplog.text
    events = [
        json.loads(row.message)["event"]
        for row in caplog.records
        if row.name == "app.jobs.evidence"
    ]
    assert events[:2] == ["evidence_interpretation_retry"] * 2
    assert events[2:] == ([] if recover else ["evidence_interpretation_failed"])


@pytest.mark.parametrize(
    "category_id", [None, UUID("99999999-9999-9999-9999-999999999999")]
)
def test_hostile_category_cannot_persist_and_amount_is_copied(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    category_id: UUID | None,
) -> None:
    case = extraction_setup
    payload = {
        **json.loads(GROCERY.fake_output()),
        "category_id": str(category_id) if category_id else None,
    }
    client = FakeClient(json.dumps(payload))
    monkeypatch.setattr(evidence, "create_semantic_provider", lambda: provider(client))
    assert case.run() is None
    (stored,) = rows(case)
    assert stored.normalized_candidate["transaction"]["amount"] == "54.7525"
    assert stored.normalized_candidate["allocations"][0]["category_id"] is None
    assert "unclassified" in stored.normalized_candidate["review_reasons"]


def test_permanent_error_and_fabricated_money_never_retry_or_publish(
    extraction_setup: ExtractionSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = extraction_setup
    for payload, error in (
        ("{}", errors.APIError(400, {"error": {"message": "PRIVATE"}})),
        (json.dumps({**json.loads(GROCERY.fake_output()), "amount": "0"}), None),
    ):
        client = FakeClient(payload, error=error)
        monkeypatch.setattr(
            evidence, "create_semantic_provider", lambda: provider(client)
        )
        with pytest.raises(evidence.EvidenceJobFailed, match="^semantic_failed$"):
            case.run()
        assert_state(case, S.FAILED, "semantic_failed")
        assert not rows(case) and len(client.calls) == 1
        case = next_run(case)
