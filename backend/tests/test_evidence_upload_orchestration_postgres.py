import asyncio
from hashlib import sha256
from io import BytesIO
from typing import Any

import psycopg
import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile
from test_evidence_upload_http_postgres import PNG, UploadSetup
from test_evidence_upload_http_postgres import upload_setup as upload_setup

from app.evidence import upload as evidence_upload
from app.evidence.contracts import (
    EvidenceCommitUnknown,
    EvidenceUploadMetadata,
    PreparedEvidenceFile,
    UploadedEvidenceBundle,
)
from app.evidence.upload import upload_evidence_bundle
from app.storage import EvidenceStorageUnavailable

__all__ = ["upload_setup"]


def prepared(data: bytes) -> PreparedEvidenceFile:
    return PreparedEvidenceFile(
        upload=UploadFile(file=BytesIO(data), filename="synthetic.png"),
        sha256=sha256(data).hexdigest(),
        media_type="image/png",
        byte_size=len(data),
    )


async def upload(setup: UploadSetup) -> UploadedEvidenceBundle:
    files = [prepared(PNG), prepared(PNG + b"2")]
    try:
        return await upload_evidence_bundle(
            engine=setup.engine,
            storage=setup.storage,
            access=setup.access,
            metadata=EvidenceUploadMetadata(),
            files=files,
        )
    finally:
        for file in files:
            await file.upload.close()


def test_orchestrator_preserves_order_and_originals(upload_setup: UploadSetup) -> None:
    body = asyncio.run(upload(upload_setup))
    assert [file.file_order for file in body.files] == [0, 1]
    assert upload_setup.rows() == (1, 2, 1)
    assert [obj[0] for obj in upload_setup.storage._objects.values()] == [
        PNG,
        PNG + b"2",
    ]


@pytest.mark.parametrize("write_then_fail", [False, True])
def test_compensates_second_put_even_if_it_wrote_before_failing(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    write_then_fail: bool,
) -> None:
    setup = upload_setup
    original = setup.storage.put_private
    calls = 0

    async def failing(**kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2 and not write_then_fail:
            raise EvidenceStorageUnavailable
        await original(**kwargs)
        if calls == 2:
            raise EvidenceStorageUnavailable

    monkeypatch.setattr(setup.storage, "put_private", failing)
    with pytest.raises(EvidenceStorageUnavailable):
        asyncio.run(upload(setup))
    assert setup.rows() == (0, 0, 0) and setup.storage._objects == {}


def test_failed_metadata_insert_rolls_back_and_removes_originals(
    upload_setup: UploadSetup,
) -> None:
    def fail_audit(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO audit_events"):
            raise RuntimeError("synthetic private diagnostic")

    event.listen(upload_setup.engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(RuntimeError):
            asyncio.run(upload(upload_setup))
    finally:
        event.remove(upload_setup.engine, "before_cursor_execute", fail_audit)
    assert upload_setup.rows() == (0, 0, 0) and upload_setup.storage._objects == {}


def test_cancellation_waits_for_put_before_deleting(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = upload_setup
    original = setup.storage.put_private

    async def scenario() -> None:
        started, release = asyncio.Event(), asyncio.Event()

        async def slow_put(**kwargs: Any) -> None:
            started.set()
            await release.wait()
            await original(**kwargs)

        monkeypatch.setattr(setup.storage, "put_private", slow_put)
        task = asyncio.create_task(upload(setup))
        await started.wait()
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert setup.rows() == (0, 0, 0) and setup.storage._objects == {}


def test_definite_commit_failure_compensates_originals(
    upload_setup: UploadSetup,
) -> None:
    def reject_commit(session: Session) -> None:
        raise IntegrityError(None, None, psycopg.errors.CheckViolation())

    event.listen(Session, "before_commit", reject_commit)
    try:
        with pytest.raises(IntegrityError):
            asyncio.run(upload(upload_setup))
    finally:
        event.remove(Session, "before_commit", reject_commit)
    assert upload_setup.rows() == (0, 0, 0)
    assert upload_setup.storage._objects == {}


def test_lost_commit_acknowledgement_retains_committed_originals(
    upload_setup: UploadSetup,
) -> None:
    def lose_acknowledgement(session: Session) -> None:
        raise OperationalError(
            None, None, psycopg.OperationalError(), connection_invalidated=True
        )

    event.listen(Session, "after_commit", lose_acknowledgement)
    try:
        with pytest.raises(EvidenceCommitUnknown):
            asyncio.run(upload(upload_setup))
    finally:
        event.remove(Session, "after_commit", lose_acknowledgement)
    assert upload_setup.rows() == (1, 2, 1)
    assert len(upload_setup.storage._objects) == 2


def test_session_close_failure_cannot_mask_unknown_commit_and_delete_originals(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingClose:
        def __enter__(self) -> object:
            return self

        def __exit__(self, *args: object) -> None:
            raise OSError("synthetic session close failure")

    def unknown_commit(**kwargs: Any) -> UploadedEvidenceBundle:
        raise EvidenceCommitUnknown

    monkeypatch.setattr(evidence_upload, "Session", lambda _: FailingClose())
    monkeypatch.setattr(evidence_upload, "persist_uploaded_bundle", unknown_commit)
    with pytest.raises(OSError):
        asyncio.run(upload(upload_setup))
    assert len(upload_setup.storage._objects) == 2


def test_response_validation_failure_rolls_back_and_compensates_originals(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    def invalid(*args: Any, **kwargs: Any) -> None:
        raise ValueError("Synthetic invalid response")

    monkeypatch.setattr(UploadedEvidenceBundle, "__init__", invalid)
    with pytest.raises(ValueError):
        asyncio.run(upload(upload_setup))
    assert upload_setup.rows() == (0, 0, 0)
    assert upload_setup.storage._objects == {}
