"""Retries, concurrency and revocation must not weaken original retention."""

import asyncio
from hashlib import sha256
from threading import Event
from typing import Any

import pytest
from sqlalchemy import update
from test_evidence_preprocessing_postgres import audits, file_row, preprocess, uploaded
from test_evidence_upload_http_postgres import UploadSetup, upload_setup

from app.auth.ledger import InsufficientLedgerRole
from app.evidence import preprocessing_service as service
from app.evidence.preprocessing import ProcessedImage, generate_image_derivatives
from app.models import LedgerMembership
from app.storage import EvidenceHashMismatch, EvidenceStorageUnavailable

__all__ = ["upload_setup"]


@pytest.mark.parametrize("cancel", [False, True])
def test_same_file_exclusion_including_cancellation_and_released_pooled_lock(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    started, release = Event(), Event()
    generate = generate_image_derivatives

    def paused(**kwargs: Any) -> ProcessedImage:
        started.set()
        assert release.wait(10), "test did not release decoder"
        return generate(**kwargs)

    monkeypatch.setattr(service, "generate_image_derivatives", paused)

    async def scenario() -> None:
        first = asyncio.create_task(preprocess(setup, row.id))
        try:
            assert await asyncio.to_thread(started.wait, 5)
            if cancel:
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
            with pytest.raises(service.EvidencePreprocessingBusy):
                await preprocess(setup, row.id)
            assert file_row(setup, row.id).original_storage_key
        finally:
            release.set()
            if not cancel:
                await first
        # Observe durable completion even when the caller stopped waiting.
        for _ in range(100):
            if file_row(setup, row.id).original_storage_key is None:
                break
            await asyncio.sleep(0.02)
        else:
            pytest.fail("cancelled caller's file operation did not finish")
        # Wait for the original thread to relinquish its advisory lock too.
        for _ in range(100):
            try:
                await preprocess(setup, row.id)
                break
            except service.EvidencePreprocessingBusy:
                await asyncio.sleep(0.02)
        else:
            pytest.fail("processing lock escaped into the connection pool")

    asyncio.run(scenario())
    assert file_row(setup, row.id).original_storage_key is None
    assert len(audits(setup, row.id)) == 2


def test_revocation_during_decode_prevents_publication_and_deletion(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    generate = generate_image_derivatives

    def revoke(**kwargs: Any) -> ProcessedImage:
        image = generate(**kwargs)
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                .values(role="viewer")
            )
        return image

    monkeypatch.setattr(service, "generate_image_derivatives", revoke)
    with pytest.raises(InsufficientLedgerRole):
        asyncio.run(preprocess(setup, row.id))
    assert list(setup.storage._objects) == [row.original_storage_key]
    assert not audits(setup, row.id)


def test_retry_rechecks_published_bytes_against_committed_verification(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    delete = setup.storage.delete

    async def fail(**kwargs: Any) -> None:
        raise EvidenceStorageUnavailable

    monkeypatch.setattr(setup.storage, "delete", fail)
    with pytest.raises(EvidenceStorageUnavailable):
        asyncio.run(preprocess(setup, row.id))
    published = file_row(setup, row.id)
    assert published.archival_storage_key
    corrupt = b"corruption with its own valid storage metadata hash"
    setup.storage._objects[published.archival_storage_key] = (
        corrupt,
        sha256(corrupt).hexdigest(),
    )
    monkeypatch.setattr(setup.storage, "delete", delete)
    with pytest.raises(EvidenceHashMismatch):
        asyncio.run(preprocess(setup, row.id))
    assert row.original_storage_key in setup.storage._objects
    assert len(audits(setup, row.id)) == 1


def test_delete_success_ack_requires_confirmed_absence(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    row = uploaded(setup)

    async def ineffective_delete(**kwargs: Any) -> None:
        return

    monkeypatch.setattr(setup.storage, "delete", ineffective_delete)
    with pytest.raises(EvidenceStorageUnavailable):
        asyncio.run(preprocess(setup, row.id))
    assert row.original_storage_key in setup.storage._objects
    assert file_row(setup, row.id).original_storage_key
    assert len(audits(setup, row.id)) == 1


def test_revocation_after_publication_prevents_original_deletion(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    row = uploaded(setup)
    get = setup.storage.get

    async def revoke_after_publish(**kwargs: Any) -> bytes:
        data = await get(**kwargs)
        if file_row(setup, row.id).archival_storage_key:
            with setup.engine.begin() as connection:
                connection.execute(
                    update(LedgerMembership)
                    .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                    .values(role="viewer")
                )
        return data

    monkeypatch.setattr(setup.storage, "get", revoke_after_publish)
    with pytest.raises(InsufficientLedgerRole):
        asyncio.run(preprocess(setup, row.id))
    assert row.original_storage_key in setup.storage._objects
    assert file_row(setup, row.id).original_storage_key
    assert len(audits(setup, row.id)) == 1
