"""Real authorization, conditional writes, and Redis idempotent delivery."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis import Redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.serializers import JSONSerializer
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import PNG, UploadSetup, code, upload_setup

from app.evidence.preprocessing_service import preprocess_evidence_file
from app.evidence.state import EvidenceTransitionConflict, transition_bundle
from app.jobs import evidence, queue
from app.models import (
    EvidenceBundle,
    EvidenceFile,
    LedgerMembership,
    Transaction,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S

__all__ = ["upload_setup", "job_runtime"]


def process(setup: UploadSetup, bundle_id: str, **kwargs: Any) -> Any:
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", actor.ledger_id)
    return setup.client.post(
        f"/api/v1/ledgers/{ledger}/evidence/bundles/{bundle_id}/process",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **kwargs,
    )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_process_authorized_and_idempotent(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.user_id == setup.access.user_id,
                LedgerMembership.ledger_id == setup.access.ledger_id,
            )
            .values(role=role)
        )
    jobs: set[UUID] = set()

    def enqueue(**kwargs: Any) -> bool:
        jobs.add(kwargs["run_id"])
        return True

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    first = process(setup, receipt["id"])
    second = process(setup, receipt["id"])
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json() == {"id": receipt["id"], "status": "queued"}
    assert first.headers["Cache-Control"] == "no-store"
    assert len(jobs) == 1
    with Session(setup.engine) as session:
        assert session.scalar(select(func.count()).select_from(Transaction)) == 0
        assert (
            session.scalar(select(func.count()).select_from(TransactionProposal)) == 0
        )


def test_process_tenant_and_role_denials_precede_queue(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()

    def enqueue(**kwargs: Any) -> bool:
        pytest.fail("denied request reached queue")

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    code(process(setup, receipt["id"], actor=setup.other), 404, "not_found")
    code(process(setup, str(uuid4()), actor=setup.other), 404, "not_found")
    code(
        process(setup, receipt["id"], actor=setup.other, ledger=setup.access.ledger_id),
        404,
        "not_found",
    )
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.user_id == setup.access.user_id,
            )
            .values(role="viewer")
        )
    code(process(setup, receipt["id"]), 403, "insufficient_ledger_role")
    code(process(setup, str(uuid4())), 403, "insufficient_ledger_role")


def test_two_sessions_only_one_transition_wins(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    bundle_id = UUID(setup.post([PNG]).json()["id"])
    barrier = Barrier(2)

    def claim() -> bool:
        with Session(setup.engine) as session, session.begin():
            barrier.wait(timeout=5)
            try:
                transition_bundle(
                    session=session,
                    access=setup.access,
                    bundle_id=bundle_id,
                    expected=S.UPLOADED,
                    target=S.QUEUED,
                    run_id=None,
                    new_run_id=uuid4(),
                )
                return True
            except EvidenceTransitionConflict:
                return False

    with ThreadPoolExecutor(2) as executor:
        assert sorted(executor.map(lambda _: claim(), range(2))) == [False, True]


def test_concurrent_process_delivers_one_real_job(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not raw_url:
        pytest.skip("GREENAPPLE_TEST_REDIS_URL is required for Redis integration tests")
    # Use the same strict local/dedicated-DB boundary as the PEI-040 worker tests.
    from urllib.parse import urlsplit

    parsed = urlsplit(raw_url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path in {
        "/12",
        "/13",
        "/14",
        "/15",
    }
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    with Redis.from_url(raw_url) as connection:
        work = Queue(
            "greenapple-test-" + uuid4().hex,
            connection=connection,
            serializer=JSONSerializer,
        )
        monkeypatch.setenv("REDIS_URL", raw_url)
        monkeypatch.setattr(queue, "evidence_queue", lambda _: work)
        try:
            with ThreadPoolExecutor(2) as executor:
                responses = list(
                    executor.map(lambda _: process(setup, receipt["id"]), range(2))
                )
            assert [response.status_code for response in responses] == [202, 202]
            assert len(work.job_ids) == 1
            job = work.fetch_job(work.job_ids[0])
            assert job is not None
            assert list(job.args)[:2] == [str(setup.access.ledger_id), receipt["id"]]
            UUID(job.args[2])
            assert not job.kwargs
            with Session(setup.engine) as session:
                assert (
                    session.scalar(select(func.count()).select_from(Transaction)) == 0
                )
                assert (
                    session.scalar(
                        select(func.count()).select_from(TransactionProposal)
                    )
                    == 0
                )
        finally:
            work.delete(delete_jobs=True)


def test_concurrent_missing_job_read_cannot_remove_new_delivery(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not raw_url:
        pytest.skip("GREENAPPLE_TEST_REDIS_URL is required for Redis integration tests")
    from urllib.parse import urlsplit

    parsed = urlsplit(raw_url)
    assert parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path in {
        "/12",
        "/13",
        "/14",
        "/15",
    }
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    missing, delivered = Event(), Event()
    fetch = Job.fetch

    def pause_missing_read(cls: type[Job], /, job_id: str, **kwargs: Any) -> Job:
        try:
            return fetch(job_id, **kwargs)
        except NoSuchJobError:
            if not missing.is_set():
                missing.set()
                assert delivered.wait(5)
            raise

    monkeypatch.setattr(Job, "fetch", classmethod(pause_missing_read))
    monkeypatch.setenv("REDIS_URL", raw_url)
    with Redis.from_url(raw_url) as connection:
        work = Queue(
            "greenapple-test-" + uuid4().hex,
            connection=connection,
            serializer=JSONSerializer,
        )
        monkeypatch.setattr(queue, "evidence_queue", lambda _: work)
        try:
            with ThreadPoolExecutor(1) as executor:
                first = executor.submit(process, setup, receipt["id"])
                try:
                    assert missing.wait(5)
                    second = process(setup, receipt["id"])
                    assert second.status_code == 202
                    assert len(work.job_ids) == 1
                finally:
                    delivered.set()
                assert first.result(timeout=5).status_code == 202
            job_id = f"evidence-{receipt['id']}-{current_run(setup, receipt['id'])}"
            assert connection.exists(Job.key_for(job_id))
            assert work.job_ids == [job_id]
        finally:
            # Also remove an orphaned hash when exercising the unfixed race.
            job_id = f"evidence-{receipt['id']}-{current_run(setup, receipt['id'])}"
            connection.delete(Job.key_for(job_id))
            work.delete(delete_jobs=True)


def current_run(setup: UploadSetup, bundle_id: str) -> str:
    with Session(setup.engine) as session:
        run_id = session.scalar(
            select(EvidenceBundle.processing_run_id).where(
                EvidenceBundle.ledger_id == setup.access.ledger_id,
                EvidenceBundle.id == UUID(bundle_id),
            )
        )
        assert run_id is not None
        return str(run_id)


def run_job(setup: UploadSetup, bundle_id: str, run_id: str) -> Any:
    return evidence.preprocess_evidence(str(setup.access.ledger_id), bundle_id, run_id)


def test_failed_retry_resets_only_failed_files_then_requires_review(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG, PNG + b"second"]).json()
    jobs: set[UUID] = set()

    def enqueue(**kwargs: Any) -> bool:
        jobs.add(kwargs["run_id"])
        return True

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    assert process(setup, receipt["id"]).status_code == 202
    original = dict(setup.storage._objects)
    key = next(iter(original))
    setup.storage._objects[key] = (b"corrupted synthetic bytes", "image/png")
    first_run = current_run(setup, receipt["id"])
    with pytest.raises(evidence.EvidenceJobFailed):
        run_job(setup, receipt["id"], first_run)
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.FAILED and bundle.failure_reason
        assert bundle.processing_started_at and bundle.processing_completed_at
        completed = session.scalar(
            select(EvidenceFile).where(EvidenceFile.original_storage_key.is_(None))
        )
        assert completed is not None
        completed_keys = (
            completed.image_storage_key,
            completed.preview_storage_key,
        )
    setup.storage._objects[key] = original[key]
    assert process(setup, receipt["id"]).status_code == 202
    second_run = current_run(setup, receipt["id"])
    assert second_run != first_run
    # A delayed old job cannot claim, reset failures, or finish the new generation.
    assert run_job(setup, receipt["id"], first_run) is None
    assert run_job(setup, receipt["id"], second_run) is None
    assert len(jobs) == 2
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert (
            bundle
            and bundle.status == S.REVIEW_REQUIRED
            and bundle.failure_reason is None
        )
        assert (
            not session.scalars(select(EvidenceFile.preprocessing_failure_code))
            .all()
            .count("invalid_content")
        )
        assert all(key in setup.storage._objects for key in completed_keys)


def test_demoted_uploader_does_not_strand_current_editor(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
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
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    response = process(
        setup, receipt["id"], actor=setup.other, ledger=setup.access.ledger_id
    )
    assert response.status_code == 202
    assert run_job(setup, receipt["id"], current_run(setup, receipt["id"])) is None
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.REVIEW_REQUIRED


def test_job_and_process_race_reuses_running_claim(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    jobs: set[UUID] = set()

    def enqueue(**kwargs: Any) -> bool:
        jobs.add(kwargs["run_id"])
        return True

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    assert process(setup, receipt["id"]).status_code == 202
    run_id = current_run(setup, receipt["id"])
    started, release = Event(), Event()
    original = preprocess_evidence_file

    async def hold(**kwargs: Any) -> None:
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        await original(**kwargs)

    monkeypatch.setattr(evidence, "preprocess_evidence_file", hold)
    with ThreadPoolExecutor(1) as executor:
        running = executor.submit(run_job, setup, receipt["id"], run_id)
        try:
            assert started.wait(5)
            response = process(setup, receipt["id"])
            assert (
                response.status_code == 202
                and response.json()["status"] == "preprocessing"
            )
            # Even a misleading terminal RQ observation cannot replace a live worker.
            monkeypatch.setattr(
                "app.evidence.processing.enqueue_preprocess_evidence",
                lambda **kwargs: False,
            )
            assert process(setup, receipt["id"]).json()["status"] == "preprocessing"
            assert current_run(setup, receipt["id"]) == run_id
            assert len(jobs) == 1
        finally:
            release.set()
        assert running.result(timeout=10) is None
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.REVIEW_REQUIRED


def test_queue_failure_is_retryable_and_sanitized(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()

    def fail(**kwargs: Any) -> bool:
        raise RuntimeError("private queue credential sentinel")

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", fail)
    response = process(setup, receipt["id"])
    code(response, 503, "evidence_processing_unavailable")
    assert "private queue" not in response.text
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.FAILED
        assert session.scalar(select(EvidenceFile.original_storage_key))
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    assert process(setup, receipt["id"]).status_code == 202


def test_missing_delivery_reuses_run_and_terminal_job_gets_fresh_run(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    deliveries: list[UUID] = []

    def ensure(**kwargs: Any) -> bool:
        deliveries.append(kwargs["run_id"])
        return len(deliveries) != 3

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", ensure)
    assert process(setup, receipt["id"]).status_code == 202
    assert process(setup, receipt["id"]).status_code == 202
    assert deliveries[0] == deliveries[1]  # A crash before enqueue is repairable.
    assert process(setup, receipt["id"]).status_code == 202
    assert len(deliveries) == 4
    assert deliveries[2] != deliveries[3]


def test_delayed_enqueue_failure_cannot_overwrite_a_new_retry(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    waiting, release = Event(), Event()
    calls: list[UUID] = []

    def enqueue(**kwargs: Any) -> bool:
        calls.append(kwargs["run_id"])
        if len(calls) == 1:
            waiting.set()
            assert release.wait(5)
            raise RuntimeError("lost enqueue reply")
        return True

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    with ThreadPoolExecutor(1) as executor:
        first = executor.submit(process, setup, receipt["id"])
        try:
            assert waiting.wait(5)
            run_id = current_run(setup, receipt["id"])
            key = next(iter(setup.storage._objects))
            setup.storage._objects[key] = (b"bad synthetic bytes", "image/png")
            with pytest.raises(evidence.EvidenceJobFailed):
                run_job(setup, receipt["id"], run_id)
            assert process(setup, receipt["id"]).status_code == 202
            newer = current_run(setup, receipt["id"])
            assert newer != run_id
        finally:
            release.set()
        assert first.result(timeout=10).status_code == 503
    with Session(setup.engine) as session:
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.QUEUED
        assert str(bundle.processing_run_id) == newer


def test_terminal_queue_state_reconciles_already_preprocessed_files(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG]).json()
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    assert process(setup, receipt["id"]).status_code == 202
    run_id = current_run(setup, receipt["id"])
    run_job(setup, receipt["id"], run_id)
    with setup.engine.begin() as connection:
        # Simulate legacy completion bookkeeping requiring a fresh fenced run.
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == UUID(receipt["id"]))
            .values(status=S.PREPROCESSING, processing_completed_at=None)
        )
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence",
        lambda **kwargs: str(kwargs["run_id"]) != run_id,
    )
    response = process(setup, receipt["id"])
    assert response.status_code == 202 and response.json()["status"] == "queued"
    assert current_run(setup, receipt["id"]) != run_id


def test_busy_bundle_retries_without_finishing_or_resetting_run(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rq import Retry
    from sqlalchemy import text

    from app.evidence.state import bundle_lock_key

    setup = job_runtime
    receipt = setup.post([PNG]).json()
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    assert process(setup, receipt["id"]).status_code == 202
    run_id = current_run(setup, receipt["id"])
    with setup.engine.connect() as connection:
        connection.execute(
            text("SELECT pg_advisory_lock(:key)"),
            {"key": bundle_lock_key(UUID(receipt["id"]))},
        )
        connection.commit()
        try:
            assert isinstance(run_job(setup, receipt["id"], run_id), Retry)
            monkeypatch.setattr(
                evidence,
                "get_current_job",
                lambda: type("Job", (), {"number_of_retries": 2})(),
            )
            with pytest.raises(evidence.EvidenceJobFailed):
                run_job(setup, receipt["id"], run_id)
            with Session(setup.engine) as session:
                bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
                assert bundle and bundle.status == S.QUEUED
        finally:
            connection.execute(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": bundle_lock_key(UUID(receipt["id"]))},
            )
            connection.commit()
    assert run_job(setup, receipt["id"], run_id) is None


def test_failed_retry_queues_while_previous_worker_releases_lock(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rq import Retry
    from sqlalchemy import text

    from app.evidence.state import bundle_lock_key

    setup = job_runtime
    receipt = setup.post([PNG]).json()
    old_run = uuid4()
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == UUID(receipt["id"]))
            .values(status=S.FAILED, processing_run_id=old_run)
        )
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    key = bundle_lock_key(UUID(receipt["id"]))
    with setup.engine.connect() as connection:
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
        connection.commit()
        try:
            response = process(setup, receipt["id"])
            assert response.status_code == 202 and response.json()["status"] == "queued"
            new_run = current_run(setup, receipt["id"])
            assert new_run != str(old_run)
            assert isinstance(run_job(setup, receipt["id"], new_run), Retry)
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
            connection.commit()
    assert run_job(setup, receipt["id"], new_run) is None


def test_lost_failure_commit_ack_cannot_poison_new_retry_files(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import OperationalError

    setup = job_runtime
    receipt = setup.post([PNG]).json()
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    process(setup, receipt["id"])
    run_id = current_run(setup, receipt["id"])
    key = next(iter(setup.storage._objects))
    original_bytes = setup.storage._objects[key]
    setup.storage._objects[key] = (b"invalid synthetic bytes", "image/png")
    original_finish = evidence._finish_run
    committed, release = Event(), Event()

    def lost_ack(*args: Any) -> evidence.Outcome:
        failed = original_finish(*args)
        if failed == evidence.Outcome.FAILED and not committed.is_set():
            committed.set()
            assert release.wait(5)
            raise OperationalError(
                None, None, RuntimeError("lost commit acknowledgement")
            )
        return failed

    monkeypatch.setattr(evidence, "_finish_run", lost_ack)
    monkeypatch.setattr(
        evidence, "get_current_job", lambda: type("Job", (), {"number_of_retries": 2})()
    )
    with ThreadPoolExecutor(1) as executor:
        old_job = executor.submit(run_job, setup, receipt["id"], run_id)
        try:
            assert committed.wait(5)
            assert process(setup, receipt["id"]).json()["status"] == "queued"
            newer = current_run(setup, receipt["id"])
            assert newer != run_id
        finally:
            release.set()
        with pytest.raises(evidence.EvidenceJobFailed):
            old_job.result(timeout=10)
    with Session(setup.engine) as session:
        assert session.scalar(select(EvidenceFile.preprocessing_failure_code)) is None
        bundle = session.get(EvidenceBundle, UUID(receipt["id"]))
        assert bundle and bundle.status == S.QUEUED
        assert str(bundle.processing_run_id) == newer
    setup.storage._objects[key] = original_bytes
    monkeypatch.setattr(evidence, "_finish_run", original_finish)
    assert run_job(setup, receipt["id"], newer) is None


@pytest.mark.parametrize("status", ["ready", "saved"])
def test_later_success_states_are_noop(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == UUID(receipt["id"]))
            .values(status=status)
        )

    def forbidden(**kwargs: Any) -> bool:
        pytest.fail("terminal success reached queue")

    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", forbidden
    )
    response = process(setup, receipt["id"])
    assert response.status_code == 200 and response.json()["status"] == status


def test_process_rejects_extra_input_and_missing_auth(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    code(
        process(setup, receipt["id"], json={"user_id": str(setup.other.user_id)}),
        422,
        "validation_error",
    )
    code(
        process(setup, receipt["id"], params={"ledger_id": str(setup.other.ledger_id)}),
        422,
        "validation_error",
    )
    code(process(setup, "invalid-id"), 404, "not_found")
    path = (
        f"/api/v1/ledgers/{setup.access.ledger_id}/evidence/"
        f"bundles/{receipt['id']}/process"
    )
    assert setup.client.post(path).status_code == 401
