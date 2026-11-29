"""Job orchestration: retry policy, privacy and duplicate-safe stage reuse."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from rq import Retry
from sqlalchemy.exc import OperationalError

from app.auth.ledger import LedgerAccess
from app.evidence.preprocessing import EvidencePreprocessingError
from app.jobs import evidence
from app.provisioning.settings import ProvisioningSettings
from app.storage import EvidenceStorageUnavailable
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings


@pytest.fixture
def job_setup(monkeypatch: pytest.MonkeyPatch) -> Any:
    access = LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role="owner")
    files = [uuid4(), uuid4()]
    state = {file: "pending" for file in files}
    calls: list[Any] = []
    engine = SimpleNamespace(dispose=lambda: None)

    async def open_storage(*args: Any) -> Any:
        return SimpleNamespace(aclose=close)

    async def close() -> None:
        pass

    async def process(**kwargs: Any) -> None:
        calls.append(kwargs["file_id"])
        state[kwargs["file_id"]] = "processed"

    def pending(*args: Any) -> Iterator[Any]:
        return iter(file for file in files if state[file] == "pending")

    def fail(**kwargs: Any) -> None:
        state[kwargs["file_id"]] = kwargs["code"]

    monkeypatch.setattr(evidence, "make_engine", lambda _: engine)
    monkeypatch.setattr(ProvisioningSettings, "from_environment", lambda: None)
    monkeypatch.setattr(EvidenceStorageSettings, "from_environment", lambda: None)
    monkeypatch.setattr(S3EvidenceStorage, "open", open_storage)
    monkeypatch.setattr(evidence, "load_editor_access", lambda *args: access)
    monkeypatch.setattr(evidence, "_pending_file_ids", pending)
    monkeypatch.setattr(evidence, "preprocess_evidence_file", process)
    monkeypatch.setattr(evidence, "mark_preprocessing_failed", fail)
    monkeypatch.setattr(evidence, "_start_run", lambda *args: uuid4())
    monkeypatch.setattr(evidence, "_has_stored_extraction", lambda *args: False)
    monkeypatch.setattr(evidence, "_prepare_extraction", lambda *args: False)
    monkeypatch.setattr(
        evidence,
        "_finish_run",
        lambda *args: evidence.Outcome.FAILED
        if any(value != "processed" for value in state.values())
        else evidence.Outcome.DONE,
    )
    job = SimpleNamespace(number_of_retries=0)
    monkeypatch.setattr(evidence, "get_current_job", lambda: job)
    return SimpleNamespace(
        access=access,
        bundle=uuid4(),
        files=files,
        state=state,
        calls=calls,
        job=job,
        engine=engine,
    )


def run(setup: Any) -> Any:
    return evidence._run_attempt(
        setup.engine,
        setup.access.ledger_id,
        setup.bundle,
        None,
        setup.job.number_of_retries >= 2,
    )


def test_job_rerun_skips_completed_files(job_setup: Any) -> None:
    assert run(job_setup) is None
    assert run(job_setup) is None
    assert job_setup.calls == job_setup.files


def test_transient_retries_then_terminal_file_failure(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def fail(**kwargs: Any) -> None:
        raise EvidenceStorageUnavailable("private-name/key/token")

    monkeypatch.setattr(evidence, "preprocess_evidence_file", fail)
    for attempt in (0, 1):
        job_setup.job.number_of_retries = attempt
        retry = run(job_setup)
        assert (
            isinstance(retry, Retry) and retry.max == 2 and retry.intervals == [10, 30]
        )
        assert set(job_setup.state.values()) == {"pending"}
    job_setup.job.number_of_retries = 2
    with pytest.raises(evidence.EvidenceJobFailed, match="preprocessing_failed"):
        run(job_setup)
    assert set(job_setup.state.values()) == {"storage_unavailable"}
    assert "private-name" not in caplog.text


def test_deterministic_failure_is_immediate_and_other_files_continue(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def process(**kwargs: Any) -> None:
        if kwargs["file_id"] == job_setup.files[0]:
            raise EvidencePreprocessingError("private corrupt filename")
        job_setup.state[kwargs["file_id"]] = "processed"

    monkeypatch.setattr(evidence, "preprocess_evidence_file", process)
    with pytest.raises(evidence.EvidenceJobFailed):
        run(job_setup)
    assert list(job_setup.state.values()) == ["invalid_content", "processed"]


def test_cross_ledger_or_missing_bundle_has_no_file_io(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evidence, "load_editor_access", lambda *args: None)
    assert run(job_setup) is None
    assert job_setup.calls == []


@pytest.mark.parametrize("boundary", ["load_editor_access", "_start_run"])
def test_transient_claim_database_failure_is_retried(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    def unavailable(*args: Any) -> None:
        raise OperationalError(None, None, RuntimeError("private database sentinel"))

    monkeypatch.setattr(evidence, boundary, unavailable)
    assert isinstance(run(job_setup), Retry)
    assert job_setup.calls == []


def test_final_preclaim_failure_cannot_poison_another_runs_files(
    job_setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(*args: Any) -> None:
        raise OperationalError(None, None, RuntimeError("private database sentinel"))

    monkeypatch.setattr(evidence, "_start_run", unavailable)
    with pytest.raises(evidence.EvidenceJobFailed):
        evidence._run_attempt(
            job_setup.engine,
            job_setup.access.ledger_id,
            job_setup.bundle,
            uuid4(),
            True,
        )
    assert set(job_setup.state.values()) == {"pending"}
    assert job_setup.calls == []
