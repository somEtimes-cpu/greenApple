"""Proposal publication through real worker, scoped PostgreSQL and synthetic OCR."""

import asyncio
import json
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from rq import Retry
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_evidence_viewer_http_postgres import get
from test_extraction_jobs_postgres import (
    ExtractionSetup,
    assert_state,
    extraction_setup,
)
from test_semantic import PRIVATE_TEXT, ResultProvider, proposal

from app.evidence.processing import request_evidence_processing
from app.extraction.service import extract_evidence_bundle
from app.jobs import evidence
from app.models import (
    EvidenceBundle,
    LedgerMembership,
    Transaction,
)
from app.models import EvidenceBundleStatus as S
from app.models import TransactionProposal as P
from app.proposals import semantic
from app.proposals import service as proposal_service
from app.proposals.context import build_interpretation_context
from app.proposals.semantic import MockSemanticProvider
from app.proposals.semantic_contracts import SemanticProposal
from app.proposals.service import get_proposal_for_ledger, interpret_evidence_bundle

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


def rows(case: ExtractionSetup) -> list[P]:
    with Session(case.upload.engine) as session:
        assert session.scalar(select(func.count()).select_from(Transaction)) == 0
        return list(
            session.scalars(select(P).where(P.evidence_bundle_id == case.bundle_id))
        )


def next_run(case: ExtractionSetup) -> ExtractionSetup:
    result = request_evidence_processing(
        engine=case.upload.engine, access=case.upload.access, bundle_id=case.bundle_id
    )
    assert result.status == S.QUEUED
    with Session(case.upload.engine) as session:
        run_id = session.scalar(
            select(EvidenceBundle.processing_run_id).where(
                EvidenceBundle.id == case.bundle_id
            )
        )
    assert run_id and run_id != case.run_id
    return replace(case, run_id=run_id)


def stage_extraction(case: ExtractionSetup) -> None:
    case.stage()
    asyncio.run(
        extract_evidence_bundle(
            engine=case.upload.engine,
            storage=case.upload.storage,
            access=case.upload.access,
            bundle_id=case.bundle_id,
            run_id=case.run_id,
            provider=case.provider,
        )
    )


def test_pipeline_pending_exact_money_and_reprocess(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    assert (
        get(case.upload, f"bundles/{case.bundle_id}").json()["pending_proposal_id"]
        is None
    )
    assert case.run() is None
    (first,) = rows(case)
    stored = case.stored()
    assert stored and first.document_extraction_id == stored.id
    assert (
        first.origin == "evidence"
        and first.status == "pending"
        and first.requires_review
    )
    assert (first.semantic_provider, first.semantic_model, first.prompt_version) == (
        "mock",
        "fixture",
        None,
    )
    assert isinstance(first.raw_model_output, dict)
    assert (first.prompt_tokens, first.output_tokens, first.thinking_tokens) == (
        None,
        None,
        None,
    )
    assert (
        first.raw_model_output["response"]["transaction"]
        == first.normalized_candidate["transaction"]
    )
    assert first.raw_model_output["response"]["review_reasons"] == [
        "missing_date",
        "missing_direction",
        "missing_transaction_kind",
        "unclassified",
    ]
    assert first.normalized_candidate["transaction"]["amount"] == "54.7525"
    with Session(case.upload.engine) as session:
        view = get_proposal_for_ledger(
            session=session, access=case.upload.access, proposal_id=first.id
        )
        assert view.candidate.transaction.amount is not None
        assert (
            view.candidate.transaction.amount.as_tuple()
            == Decimal("54.7525").as_tuple()
        )
        assert view.candidate.allocations[0].amount == Decimal("54.7525")
    assert_state(case, S.REVIEW_REQUIRED)
    assert get(case.upload, f"bundles/{case.bundle_id}").json()[
        "pending_proposal_id"
    ] == str(first.id)
    assert case.run() is None and len(rows(case)) == 1
    second_run = next_run(case)
    assert second_run.run() is None
    proposals = rows(case)
    assert len(proposals) == 2
    assert {p.id: p.status for p in proposals}[first.id] == "superseded"
    (pending,) = [p for p in proposals if p.status == "pending"]
    assert pending.document_extraction_id != first.document_extraction_id
    assert get(case.upload, f"bundles/{case.bundle_id}").json()[
        "pending_proposal_id"
    ] == str(pending.id)


@pytest.mark.parametrize(
    "failure", ["malformed", "timeout", "exception", "oversized", "jsonb_text"]
)
@pytest.mark.parametrize("previous", [False, True])
def test_semantic_failure_preserves_extraction_and_pending(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
    previous: bool,
) -> None:
    case = extraction_setup
    if previous:
        case.run()
        case = next_run(case)
    before = [(p.id, p.status, p.normalized_candidate) for p in rows(case)]

    class Failed(MockSemanticProvider):
        async def interpret(self, **kwargs: Any) -> SemanticProposal:
            if failure == "timeout":
                await asyncio.Event().wait()
            if failure == "exception":
                raise RuntimeError(PRIVATE_TEXT)
            if failure == "oversized":
                return proposal()
            if failure == "jsonb_text":
                candidate = proposal()
                return candidate.model_copy(
                    update={
                        "transaction": candidate.transaction.model_copy(
                            update={"notes": PRIVATE_TEXT + "\x00"}
                        )
                    }
                )
            return proposal().model_copy(update={"overall_confidence": PRIVATE_TEXT})

    monkeypatch.setattr(evidence, "create_semantic_provider", Failed)
    monkeypatch.setattr(semantic, "PROVIDER_TIMEOUT_SECONDS", 0.01)
    if failure == "oversized":
        monkeypatch.setattr(semantic, "MAX_SEMANTIC_OUTPUT_BYTES", 1)
    if failure == "timeout":
        monkeypatch.setattr(
            evidence, "get_current_job", lambda: SimpleNamespace(number_of_retries=2)
        )
    with pytest.raises(evidence.EvidenceJobFailed) as caught:
        case.run()
    assert_state(case, S.FAILED, "semantic_failed")
    stored = case.stored()
    assert stored and stored.processing_run_id == case.run_id
    assert [(p.id, p.status, p.normalized_candidate) for p in rows(case)] == before
    assert "semantic_failed" in caplog.text
    assert str(caught.value) == "semantic_failed"
    for record in caplog.records:
        if record.name == "app.jobs.evidence":
            assert record.exc_info is None and record.stack_info is None
            assert set(json.loads(record.getMessage())) == {
                "event",
                "ledger_id",
                "bundle_id",
                "reason_code",
                "at",
                "cause",
            }
    rendered = caplog.text + "".join(traceback.format_exception(caught.value))
    assert (
        PRIVATE_TEXT not in rendered
        and "54.7525" not in rendered
        and "SYNTHETIC" not in rendered
    )


def test_context_is_clean_and_hint_and_provider_metadata_are_used(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = extraction_setup
    build = build_interpretation_context
    calls = []

    def context(session: Session, **kwargs: Any) -> Any:
        assert not session.in_transaction() and not session.new and not session.dirty
        calls.append(kwargs["merchant_hint"])
        return build(session, **kwargs)

    monkeypatch.setattr(proposal_service, "build_interpretation_context", context)
    result = proposal().model_copy(
        update={"candidate_reimbursement_group_ids": [uuid4()]}
    )
    monkeypatch.setattr(
        evidence, "create_semantic_provider", lambda: ResultProvider(result)
    )
    case.run()
    assert case.result.merchant_raw is not None
    assert calls == [case.result.merchant_raw.value]
    (first,) = rows(case)
    assert first.requires_review and not result.needs_review
    with Session(case.upload.engine) as session:
        view = get_proposal_for_ledger(
            session=session, access=case.upload.access, proposal_id=first.id
        )
        assert view.candidate.transaction == result.transaction
        assert view.candidate.needs_review
        assert view.candidate.candidate_reimbursement_group_ids == []
        assert "unsupported_reimbursement" in view.candidate.review_reasons
        assert isinstance(first.raw_model_output, dict)
        assert first.raw_model_output["response"] == result.model_dump(mode="json")


def test_two_simultaneous_interpretations_publish_one_pending(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    stage_extraction(case)
    barrier = Barrier(2)

    class Concurrent(MockSemanticProvider):
        async def interpret(self, **kwargs: Any) -> SemanticProposal:
            await asyncio.to_thread(barrier.wait, 5)
            return await super().interpret(**kwargs)

    def run() -> None:
        asyncio.run(
            interpret_evidence_bundle(
                engine=case.upload.engine,
                access=case.upload.access,
                bundle_id=case.bundle_id,
                run_id=case.run_id,
                provider=Concurrent(),
            )
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run) for _ in range(2)]
        for future in futures:
            future.result(timeout=15)
    (first,) = rows(case)
    assert first.status == "pending"
    assert_state(case, S.REVIEW_REQUIRED)


@pytest.mark.parametrize("change", ["revoked", "new_run"])
def test_publication_rechecks_membership_and_run(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    case = extraction_setup
    newer = uuid4()

    class Changed(MockSemanticProvider):
        async def interpret(self, **kwargs: Any) -> SemanticProposal:
            with case.upload.engine.begin() as connection:
                if change == "revoked":
                    connection.execute(
                        update(LedgerMembership)
                        .where(
                            LedgerMembership.ledger_id == case.upload.access.ledger_id
                        )
                        .values(role="viewer")
                    )
                else:
                    connection.execute(
                        update(EvidenceBundle)
                        .where(EvidenceBundle.id == case.bundle_id)
                        .values(status=S.QUEUED, processing_run_id=newer)
                    )
            return await super().interpret(**kwargs)

    monkeypatch.setattr(evidence, "create_semantic_provider", Changed)
    assert case.run() is None
    assert rows(case) == [] and case.stored() is not None
    assert_state(case, S.INTERPRETING if change == "revoked" else S.QUEUED)


def test_retry_after_proposal_commit_does_not_repeat_provider(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = extraction_setup
    original = proposal_service.interpret_evidence_bundle
    calls = []

    async def lost_ack(**kwargs: Any) -> None:
        calls.append(True)
        await original(**kwargs)
        raise OperationalError(None, None, RuntimeError(PRIVATE_TEXT))

    monkeypatch.setattr(evidence, "interpret_evidence_bundle", lost_ack)
    assert isinstance(case.run(), Retry)
    assert_state(case, S.REVIEW_REQUIRED)
    assert case.run() is None
    assert len(calls) == len(rows(case)) == 1


def test_transient_context_failure_retries_and_marks_terminal(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.proposals.context import InterpretationContextUnavailable

    case = extraction_setup

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise InterpretationContextUnavailable

    monkeypatch.setattr(proposal_service, "build_interpretation_context", unavailable)
    for attempt in range(3):
        monkeypatch.setattr(
            evidence,
            "get_current_job",
            lambda: SimpleNamespace(number_of_retries=attempt),
        )
        if attempt < 2:
            assert isinstance(case.run(), Retry)
            assert_state(case, S.INTERPRETING)
        else:
            with pytest.raises(evidence.EvidenceJobFailed):
                case.run()
    assert_state(case, S.FAILED, "semantic_failed")
    assert case.stored() is not None and rows(case) == []
