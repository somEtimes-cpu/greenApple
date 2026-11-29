"""Real ledger/DB boundary; only synthetic uploads and private storage fakes."""

import asyncio
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from test_evidence_media_validation import pdf
from test_evidence_preprocessing import synthetic_image
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
from app.evidence.service import EvidenceNotFound
from app.models import AuditEvent, EvidenceFile, LedgerMembership
from app.storage import EvidenceHashMismatch, EvidenceStorageUnavailable

__all__ = ["upload_setup"]


def uploaded(setup: UploadSetup, data: bytes | None = None) -> EvidenceFile:
    response = setup.post(
        [data if data is not None else synthetic_image(orientation=6)[0]]
    )
    assert response.status_code == 201, response.text
    return file_row(setup, UUID(response.json()["files"][0]["id"]))


def file_row(setup: UploadSetup, file_id: UUID) -> EvidenceFile:
    with Session(setup.engine) as session:
        return session.scalars(
            select(EvidenceFile).where(
                EvidenceFile.ledger_id == setup.access.ledger_id,
                EvidenceFile.id == file_id,
            )
        ).one()


def audits(setup: UploadSetup, file_id: UUID) -> list[AuditEvent]:
    with Session(setup.engine) as session:
        return list(
            session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.ledger_id == setup.access.ledger_id,
                    AuditEvent.resource_id == file_id,
                )
                .order_by(AuditEvent.created_at)
            )
        )


async def preprocess(setup: UploadSetup, file_id: UUID) -> None:
    from app.evidence.preprocessing_service import preprocess_evidence_file

    await preprocess_evidence_file(
        engine=setup.engine, storage=setup.storage, access=setup.access, file_id=file_id
    )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_publish_verified_derivatives_then_delete_and_record_idempotently(
    upload_setup: UploadSetup, role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    original_delete = setup.storage.delete

    async def assert_publish_before_delete(**kwargs: Any) -> None:
        published = file_row(setup, row.id)
        assert published.image_storage_key and published.preview_storage_key
        assert published.original_storage_key
        assert [a.event_type for a in audits(setup, row.id)] == [
            "evidence.preprocessed"
        ]
        await original_delete(**kwargs)

    monkeypatch.setattr(setup.storage, "delete", assert_publish_before_delete)
    asyncio.run(preprocess(setup, row.id))
    result = file_row(setup, row.id)
    assert result.original_storage_key is None
    assert result.sha256 == row.sha256
    assert result.byte_size_original == row.byte_size_original
    assert result.media_type == "image/jpeg" and result.file_order == 0
    assert (result.source_width, result.source_height) == (40, 80)
    assert result.byte_size_image
    assert result.archival_storage_key is result.processing_storage_key is None
    assert result.thumbnail_storage_key is None
    assert row.original_storage_key not in setup.storage._objects
    events = audits(setup, row.id)
    assert [a.event_type for a in events] == [
        "evidence.preprocessed",
        "evidence.original_deleted",
    ]
    assert events[0].metadata_json and "image" in events[0].metadata_json
    before = dict(setup.storage._objects)
    asyncio.run(preprocess(setup, row.id))
    assert setup.storage._objects == before
    assert len(audits(setup, row.id)) == 2


@pytest.mark.parametrize("failure", ["verify", "write", "publish", "commit_unknown"])
def test_prepublication_failures_never_delete_original(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    original_get, original_put = setup.storage.get, setup.storage.put_private

    async def corrupt(**kwargs: Any) -> bytes:
        data = await original_get(**kwargs)
        return b"corrupt" if "/image/" in kwargs["key"] else data

    async def fail_put(**kwargs: Any) -> None:
        await original_put(**kwargs)
        if "/preview/" in kwargs["key"]:
            raise EvidenceStorageUnavailable

    def reject_publish(*args: Any, **kwargs: Any) -> None:
        statement = args[2]
        if statement.startswith("UPDATE evidence_files"):
            raise RuntimeError("synthetic publish failure")

    def lost_ack(session: Session) -> None:
        if any(
            a.event_type == "evidence.preprocessed"
            for a in session.info.get("events", [])
        ):
            raise RuntimeError("synthetic lost acknowledgement")

    # after_commit fails after durable rows exist; the original must still survive.
    def after_flush(session: Session, context: Any) -> None:
        session.info["events"] = [a for a in session.new if isinstance(a, AuditEvent)]

    if failure == "verify":
        monkeypatch.setattr(setup.storage, "get", corrupt)
    elif failure == "write":
        monkeypatch.setattr(setup.storage, "put_private", fail_put)
    elif failure == "publish":
        event.listen(setup.engine, "before_cursor_execute", reject_publish)
    else:
        event.listen(Session, "after_flush", after_flush)
        event.listen(Session, "after_commit", lost_ack)
    try:
        with pytest.raises(
            (EvidenceHashMismatch, EvidenceStorageUnavailable, RuntimeError)
        ):
            asyncio.run(preprocess(setup, row.id))
    finally:
        if failure == "publish":
            event.remove(setup.engine, "before_cursor_execute", reject_publish)
        elif failure == "commit_unknown":
            event.remove(Session, "after_flush", after_flush)
            event.remove(Session, "after_commit", lost_ack)
    assert row.original_storage_key in setup.storage._objects
    assert file_row(setup, row.id).original_storage_key == row.original_storage_key
    assert not any(
        a.event_type == "evidence.original_deleted" for a in audits(setup, row.id)
    )
    monkeypatch.setattr(setup.storage, "get", original_get)
    monkeypatch.setattr(setup.storage, "put_private", original_put)
    asyncio.run(preprocess(setup, row.id))
    assert file_row(setup, row.id).original_storage_key is None
    assert len(audits(setup, row.id)) == 2


@pytest.mark.parametrize("after_delete", [False, True])
def test_interrupted_deletion_can_resume_from_published_derivatives(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, after_delete: bool
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    original_delete = setup.storage.delete

    async def fail_delete(**kwargs: Any) -> None:
        if after_delete:
            await original_delete(**kwargs)
        raise EvidenceStorageUnavailable

    monkeypatch.setattr(setup.storage, "delete", fail_delete)
    with pytest.raises(EvidenceStorageUnavailable):
        asyncio.run(preprocess(setup, row.id))
    assert file_row(setup, row.id).original_storage_key
    assert file_row(setup, row.id).image_storage_key
    monkeypatch.setattr(setup.storage, "delete", original_delete)
    asyncio.run(preprocess(setup, row.id))
    assert file_row(setup, row.id).original_storage_key is None
    assert len(audits(setup, row.id)) == 2


@pytest.mark.parametrize("denial", ["foreign", "unknown", "revoked", "viewer"])
def test_denied_membership_or_file_does_no_storage_io(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, denial: str
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    expected: type[Exception] = EvidenceNotFound
    if denial == "foreign":
        setup.access = setup.other
    elif denial == "unknown":
        row.id = uuid4()
    elif denial == "revoked":
        with setup.engine.begin() as connection:
            connection.execute(
                delete(LedgerMembership).where(
                    LedgerMembership.ledger_id == setup.access.ledger_id
                )
            )
        expected = LedgerNotFound
    else:
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                .values(role="viewer")
            )
        expected = InsufficientLedgerRole

    async def no_io(**kwargs: Any) -> bytes:
        raise AssertionError("denial must precede object IO")

    monkeypatch.setattr(setup.storage, "get", no_io)
    with pytest.raises(expected):
        asyncio.run(preprocess(setup, row.id))


def test_original_key_from_another_file_is_rejected(upload_setup: UploadSetup) -> None:
    from app.evidence.preprocessing import EvidencePreprocessingError

    setup = upload_setup
    row, other = uploaded(setup), uploaded(setup, PNG)
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id == row.id)
            .values(original_storage_key=other.original_storage_key)
        )
    with pytest.raises(EvidencePreprocessingError):
        asyncio.run(preprocess(setup, row.id))
    assert row.original_storage_key in setup.storage._objects
    assert other.original_storage_key in setup.storage._objects


def test_pdf_publishes_verified_raster_derivatives_and_retires_original(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    data = pdf()
    row = uploaded(setup, data)
    asyncio.run(preprocess(setup, row.id))
    result = file_row(setup, row.id)
    assert result.original_storage_key is None
    assert result.image_storage_key and result.preview_storage_key
    assert result.sha256 == sha256(data).hexdigest()
    assert len(audits(setup, row.id)) == 2
