"""Real ledger/file boundaries and a real Redis burst worker; synthetic bytes."""

import os
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from rq.serializers import JSONSerializer
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup
from test_evidence_viewer_http_postgres import get

from app.evidence.processing import request_evidence_processing
from app.jobs import evidence, queue
from app.models import AuditEvent, EvidenceFile, LedgerMembership
from app.storage import EvidenceStorageUnavailable
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

__all__ = ["upload_setup"]


@pytest.fixture
def job_runtime(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> UploadSetup:
    setup = upload_setup
    monkeypatch.setenv(
        "DATABASE_URL", setup.engine.url.render_as_string(hide_password=False)
    )

    async def open_storage(*args: Any) -> Any:
        return setup.storage

    monkeypatch.setattr(S3EvidenceStorage, "open", open_storage)
    monkeypatch.setattr(EvidenceStorageSettings, "from_environment", lambda: None)
    return setup


def test_real_job_is_scoped_and_duplicate_safe(
    job_runtime: UploadSetup,
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG, PNG + b"second"]).json()
    assert (
        evidence.preprocess_evidence(str(setup.other.ledger_id), receipt["id"]) is None
    )
    assert [
        f["state"] for f in get(setup, f"bundles/{receipt['id']}").json()["files"]
    ] == ["not_processed"] * 2
    evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"])
    before = dict(setup.storage._objects)
    with Session(setup.engine) as session:
        audit_ids = set(session.scalars(select(AuditEvent.id)))
    evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"])
    assert setup.storage._objects == before
    with Session(setup.engine) as session:
        assert set(session.scalars(select(AuditEvent.id))) == audit_ids
    assert [
        f["state"] for f in get(setup, f"bundles/{receipt['id']}").json()["files"]
    ] == ["processed"] * 2


def test_job_rechecks_revocation_before_storage(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="viewer")
        )

    async def forbidden(*args: Any) -> Any:
        raise AssertionError("no storage before authorization")

    monkeypatch.setattr(S3EvidenceStorage, "open", forbidden)
    assert (
        evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"]) is None
    )
    assert len(setup.storage._objects) == 1


def test_corruption_is_durable_failed_and_retains_original(
    job_runtime: UploadSetup,
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    with Session(setup.engine) as session:
        row = session.get(EvidenceFile, UUID(receipt["files"][0]["id"]))
        assert row and row.original_storage_key
        key = row.original_storage_key
    setup.storage._objects[key] = (b"corrupted synthetic bytes", "image/png")
    with pytest.raises(evidence.EvidenceJobFailed):
        evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"])
    assert (
        get(setup, f"bundles/{receipt['id']}").json()["files"][0]["state"] == "failed"
    )
    with Session(setup.engine) as session:
        row = session.get(EvidenceFile, UUID(receipt["files"][0]["id"]))
        assert row and row.preprocessing_failure_code == "invalid_content"
    assert key in setup.storage._objects


def test_storage_open_exhaustion_marks_pending_file_failed(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()

    async def fail(*args: Any) -> Any:
        raise EvidenceStorageUnavailable

    monkeypatch.setattr(S3EvidenceStorage, "open", fail)
    monkeypatch.setattr(
        evidence,
        "get_current_job",
        lambda: type("Job", (), {"number_of_retries": 2, "id": "synthetic-job"})(),
    )
    with pytest.raises(evidence.EvidenceJobFailed):
        evidence.preprocess_evidence(str(setup.access.ledger_id), receipt["id"])
    assert (
        get(setup, f"bundles/{receipt['id']}").json()["files"][0]["state"] == "failed"
    )


@pytest.mark.parametrize("outcome", ["processed", "retry_exhausted", "deterministic"])
@pytest.mark.parametrize("legacy", [False, True])
def test_enqueue_and_burst_worker_execute_real_preprocessing(
    job_runtime: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    legacy: bool,
) -> None:
    raw_url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not raw_url:
        pytest.skip("GREENAPPLE_TEST_REDIS_URL is required for Redis integration tests")
    parsed = urlsplit(raw_url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.path not in {
        "/12",
        "/13",
        "/14",
        "/15",
    }:
        raise ValueError("Redis tests require local dedicated DB 12, 13, 14 or 15")
    setup = job_runtime
    monkeypatch.setenv("REDIS_URL", raw_url)
    with Redis.from_url(raw_url) as connection:
        work = Queue(
            "greenapple-test-" + uuid4().hex,
            connection=connection,
            serializer=JSONSerializer,
        )
        monkeypatch.setattr(queue, "evidence_queue", lambda _: work)
        if not legacy:
            monkeypatch.setattr(
                "app.evidence.http.request_evidence_processing",
                request_evidence_processing,
            )
        job_ids: list[str] = []
        try:
            receipt = setup.post([PNG]).json()
            if legacy:
                work.enqueue(
                    "app.jobs.evidence.preprocess_evidence",
                    str(setup.access.ledger_id),
                    receipt["id"],
                )
            job_ids = work.job_ids
            assert len(job_ids) == 1
            job = work.fetch_job(job_ids[0])
            assert job is not None
            assert list(job.args)[:2] == [str(setup.access.ledger_id), receipt["id"]]
            if not legacy:
                UUID(job.args[2])
            assert not job.kwargs
            assert (
                get(setup, f"bundles/{receipt['id']}").json()["files"][0]["state"]
                == "not_processed"
            )
            if outcome == "retry_exhausted":

                async def fail_get(**kwargs: Any) -> bytes:
                    raise EvidenceStorageUnavailable("private name/key/token")

                monkeypatch.setattr(setup.storage, "get", fail_get)
            elif outcome == "deterministic":
                key = next(iter(setup.storage._objects))
                setup.storage._objects[key] = (b"corrupt", "image/png")
            worker = SimpleWorker(
                [work], connection=connection, serializer=JSONSerializer
            )
            worker.work(burst=True)
            if outcome == "retry_exhausted":
                scheduled = work.scheduled_job_registry
                for attempt, interval in ((1, 10), (2, 30)):
                    job = work.fetch_job(job_ids[0])
                    assert job is not None
                    assert job.get_status() == "scheduled"
                    assert job.number_of_retries == attempt
                    remaining = (
                        scheduled.get_scheduled_time(job) - datetime.now(UTC)
                    ).total_seconds()
                    assert 0 < remaining <= interval
                    assert (
                        get(setup, f"bundles/{receipt['id']}").json()["files"][0][
                            "state"
                        ]
                        == "not_processed"
                    )
                    # Promote only this job; no sleep or changes to other queues.
                    scheduled.remove(job)
                    work.enqueue_job(job)
                    worker.work(burst=True)
            expected = "processed" if outcome == "processed" else "failed"
            assert job.get_status(refresh=True) == (
                "finished" if outcome == "processed" else "failed"
            )
            assert (
                get(setup, f"bundles/{receipt['id']}").json()["files"][0]["state"]
                == expected
            )
            if expected == "failed":
                result = job.latest_result()
                assert result is not None
                assert "private name/key/token" not in (result.exc_string or "")
                assert job.id in work.failed_job_registry.get_job_ids()

        finally:
            for job_id in job_ids:
                job = work.fetch_job(job_id)
                if job is not None:
                    job.delete()
            work.delete(delete_jobs=True)
