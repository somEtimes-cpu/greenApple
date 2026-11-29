"""Worker compatibility at stage, cleanup and actor-refresh boundaries."""

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from rq import Retry
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs import job_setup, run
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.extraction.ocr import ExtractionError, ExtractionUnavailable
from app.jobs import evidence
from app.models import EvidenceBundle, EvidenceFile, LedgerMembership
from app.models import EvidenceBundleStatus as S
from app.proposals.semantic import SemanticError
from app.storage import EvidenceStorageUnavailable
from app.storage.s3 import S3EvidenceStorage

__all__ = ["job_setup", "job_runtime", "upload_setup"]


@pytest.mark.parametrize(
    ("stage", "error", "event", "reason", "public_code"),
    [
        (
            "extract",
            ExtractionError,
            "evidence_extraction_failed",
            "extraction_failed",
            "extraction_failed",
        ),
        (
            "extract",
            ExtractionUnavailable,
            "evidence_extraction_failed",
            "extraction_failed",
            "extraction_failed",
        ),
        (
            "interpret",
            SemanticError,
            "evidence_interpretation_failed",
            "semantic_failed",
            "semantic_failed",
        ),
        (
            "extract",
            EvidenceStorageUnavailable,
            "evidence_preprocessing_failed",
            "storage_unavailable",
            "preprocessing_failed",
        ),
        (
            "interpret",
            EvidenceStorageUnavailable,
            "evidence_preprocessing_failed",
            "storage_unavailable",
            "preprocessing_failed",
        ),
        (
            "extract",
            RuntimeError,
            "evidence_job_failed",
            "preprocessing_failed",
            "preprocessing_failed",
        ),
    ],
)
def test_stage_failure_preserves_public_message_and_exact_log(
    job_setup: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    stage: str,
    error: type[Exception],
    event: str,
    reason: str,
    public_code: str,
) -> None:
    async def succeed(**kwargs: Any) -> None:
        pass

    async def fail(**kwargs: Any) -> None:
        raise error()

    job_setup.job.number_of_retries = 2
    stored = iter((False, True))
    monkeypatch.setattr(evidence, "_has_stored_extraction", lambda *args: next(stored))
    monkeypatch.setattr(evidence, "_prepare_extraction", lambda *args: True)
    monkeypatch.setattr(evidence, "extract_evidence_bundle", succeed)
    monkeypatch.setattr(evidence, "interpret_evidence_bundle", succeed)
    monkeypatch.setattr(evidence, f"{stage}_evidence_bundle", fail)
    with pytest.raises(evidence.EvidenceJobFailed) as caught:
        run(job_setup)
    assert str(caught.value) == public_code
    logged = [json.loads(record.message) for record in caplog.records]
    assert [
        {k: v for k, v in fields.items() if k not in {"at", "cause"}}
        for fields in logged
    ] == [
        {
            "event": event,
            "ledger_id": str(job_setup.access.ledger_id),
            "bundle_id": str(job_setup.bundle),
            "reason_code": reason,
        }
    ]
    assert logged[0]["at"].startswith("app/jobs/evidence.py:")


def test_storage_close_failure_overrides_extraction_failure_before_interpretation(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def close() -> None:
        raise EvidenceStorageUnavailable("private close payload")

    async def open_storage(*args: Any) -> Any:
        return SimpleNamespace(aclose=close)

    async def extract(**kwargs: Any) -> None:
        raise ExtractionError()

    async def interpret(**kwargs: Any) -> None:
        pytest.fail("interpretation must not run after storage cleanup failure")

    monkeypatch.setattr(S3EvidenceStorage, "open", open_storage)
    monkeypatch.setattr(evidence, "_prepare_extraction", lambda *args: True)
    monkeypatch.setattr(evidence, "extract_evidence_bundle", extract)
    monkeypatch.setattr(evidence, "interpret_evidence_bundle", interpret)
    retry = run(job_setup)
    assert isinstance(retry, Retry) and retry.max == 2 and retry.intervals == [10, 30]
    assert [json.loads(record.message)["event"] for record in caplog.records] == [
        "evidence_extraction_failed",
        "evidence_preprocessing_retry",
    ]
    assert "private" not in caplog.text


@pytest.mark.parametrize("demote_at", ["claim", "final_failure"])
def test_replacement_editor_is_resolved_after_transaction_boundary(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch, demote_at: str
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    bundle_id = UUID(receipt["id"])

    def replace_editor() -> None:
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(
                    LedgerMembership.ledger_id == setup.access.ledger_id,
                    LedgerMembership.user_id == setup.access.user_id,
                )
                .values(role="viewer")
            )
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=setup.other.user_id,
                    role="editor",
                )
            )

    if demote_at == "claim":
        start_run = evidence._start_run

        def claim(*args: Any) -> UUID | None:
            result = start_run(*args)
            replace_editor()
            return result

        monkeypatch.setattr(evidence, "_start_run", claim)
        assert (
            evidence.preprocess_evidence(str(setup.access.ledger_id), str(bundle_id))
            is None
        )
        expected_status, expected_reason = S.REVIEW_REQUIRED, None
    else:

        async def unavailable(*args: Any) -> Any:
            replace_editor()
            raise EvidenceStorageUnavailable("private storage payload")

        monkeypatch.setattr(S3EvidenceStorage, "open", unavailable)
        monkeypatch.setattr(
            evidence,
            "get_current_job",
            lambda: SimpleNamespace(id=str(uuid4()), number_of_retries=2),
        )
        with pytest.raises(evidence.EvidenceJobFailed, match="^preprocessing_failed$"):
            evidence.preprocess_evidence(str(setup.access.ledger_id), str(bundle_id))
        expected_status, expected_reason = S.FAILED, "preprocessing_failed"
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, bundle_id)
        assert bundle and bundle.status == expected_status
        assert bundle.failure_reason == expected_reason
        if demote_at == "final_failure":
            assert (
                session.scalar(select(EvidenceFile.preprocessing_failure_code))
                == "storage_unavailable"
            )


def test_revocation_during_storage_close_precedes_semantic_factory_error(
    job_runtime: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()

    async def close() -> None:
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                .values(role="viewer")
            )

    monkeypatch.setattr(setup.storage, "aclose", close)
    monkeypatch.setenv("SEMANTIC_PROVIDER", "invalid")
    assert (
        evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"]) is None
    )
    assert caplog.records == []
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.EXTRACTING
        assert bundle.failure_reason is None
