import asyncio
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.storage import (
    EvidenceHashMismatch,
    EvidenceObjectNotFound,
    EvidenceStorage,
    evidence_key,
)
from app.storage.memory import MemoryEvidenceStorage

OWNER = LedgerAccess(user_id=UUID(int=1), ledger_id=UUID(int=2), role="owner")
BUNDLE = UUID(int=3)
FILE = UUID(int=4)
DATA = b"synthetic evidence"
DIGEST = sha256(DATA).hexdigest()
KEY = (
    "ledgers/00000000-0000-0000-0000-000000000002/evidence/"
    "00000000-0000-0000-0000-000000000003/original/"
    "00000000-0000-0000-0000-000000000004"
)


@pytest.mark.parametrize("page_number", [0, -1, 21, True])
def test_processing_page_key_rejects_invalid_page_number(page_number: int) -> None:
    with pytest.raises(EvidenceObjectNotFound):
        evidence_key(
            access=OWNER,
            bundle_id=BUNDLE,
            file_id=FILE,
            variant="processing",
            page_number=page_number,
        )


def test_processing_pages_have_distinct_ledger_scoped_keys() -> None:
    keys = {
        evidence_key(
            access=OWNER,
            bundle_id=BUNDLE,
            file_id=FILE,
            variant="processing",
            page_number=number,
        )
        for number in range(1, 21)
    }
    assert len(keys) == 20
    assert all(
        f"ledgers/{OWNER.ledger_id}/evidence/{BUNDLE}/processing/" in key
        for key in keys
    )
    with pytest.raises(EvidenceObjectNotFound):
        evidence_key(
            access=OWNER,
            bundle_id=BUNDLE,
            file_id=FILE,
            variant="original",
            page_number=2,
        )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_private_storage_round_trip_and_idempotent_delete(role: str) -> None:
    storage: EvidenceStorage = MemoryEvidenceStorage()
    writer = OWNER.model_copy(update={"user_id": UUID(int=5), "role": role})
    assert (
        evidence_key(access=OWNER, bundle_id=BUNDLE, file_id=FILE, variant="original")
        == KEY
    )
    assert not asyncio.run(storage.exists(access=OWNER, key=KEY))
    with pytest.raises(EvidenceObjectNotFound):
        asyncio.run(storage.get(access=OWNER, key=KEY))
    asyncio.run(
        storage.put_private(
            access=writer, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
        )
    )
    viewer = OWNER.model_copy(update={"role": "viewer"})
    assert asyncio.run(storage.get(access=viewer, key=KEY)) == DATA
    assert asyncio.run(storage.exists(access=viewer, key=KEY))
    for ttl in (None, 1, 300):
        url = asyncio.run(
            storage.create_download_url(access=viewer, key=KEY, expires_seconds=ttl)
        )
        assert urlsplit(url).hostname == "evidence.invalid"
        assert parse_qs(urlsplit(url).query)["X-Amz-Expires"] == [str(ttl or 300)]
    asyncio.run(storage.delete(access=writer, key=KEY))
    asyncio.run(storage.delete(access=writer, key=KEY))
    assert not asyncio.run(storage.exists(access=OWNER, key=KEY))
    with pytest.raises(EvidenceObjectNotFound):
        asyncio.run(storage.create_download_url(access=OWNER, key=KEY))
    asyncio.run(storage.aclose())


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_foreign_and_malformed_keys_never_grant_access(role: str) -> None:
    storage = MemoryEvidenceStorage()
    access = LedgerAccess.model_validate(
        {"user_id": UUID(int=5), "ledger_id": UUID(int=6), "role": role}
    )
    for key in (
        KEY,
        KEY + "/extra",
        KEY.replace("original", "../original"),
        KEY.replace("ledgers", "%6cedgers"),
        "private-sentinel",
    ):
        for operation in (
            storage.get(access=access, key=key),
            storage.exists(access=access, key=key),
            storage.delete(access=access, key=key),
            storage.create_download_url(access=access, key=key),
            storage.put_private(
                access=access,
                key=key,
                data=DATA,
                sha256=DIGEST,
                media_type="image/png",
            ),
        ):
            with pytest.raises(EvidenceObjectNotFound) as error:
                asyncio.run(operation)
            assert "private-sentinel" not in str(error.value)


def test_viewer_cannot_overwrite_or_delete_evidence() -> None:
    storage = MemoryEvidenceStorage()
    asyncio.run(
        storage.put_private(
            access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
        )
    )
    viewer = OWNER.model_copy(update={"role": "viewer"})
    for operation in (
        storage.delete(access=viewer, key=KEY),
        storage.put_private(
            access=viewer,
            key=KEY,
            data=b"",
            sha256=sha256(b"").hexdigest(),
            media_type="image/png",
        ),
    ):
        with pytest.raises(InsufficientLedgerRole):
            asyncio.run(operation)
    assert asyncio.run(storage.get(access=OWNER, key=KEY)) == DATA


@pytest.mark.parametrize("digest", ["0" * 64, DIGEST.upper(), "x", ""])
def test_hash_rejected_before_persistence(digest: str) -> None:
    storage = MemoryEvidenceStorage()
    with pytest.raises((EvidenceHashMismatch, ValueError)):
        asyncio.run(
            storage.put_private(
                access=OWNER, key=KEY, data=DATA, sha256=digest, media_type="image/png"
            )
        )
    assert not asyncio.run(storage.exists(access=OWNER, key=KEY))


@pytest.mark.parametrize(
    "media_type", ["text/html", "application/zip", "image/png\r\nx: y"]
)
def test_unsupported_media_type_rejected(media_type: str) -> None:
    storage = MemoryEvidenceStorage()
    with pytest.raises(ValueError):
        asyncio.run(
            storage.put_private(
                access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type=media_type
            )
        )
    assert not asyncio.run(storage.exists(access=OWNER, key=KEY))


def test_oversize_rejected_before_persistence() -> None:
    storage = MemoryEvidenceStorage()
    data = b"x" * (20 * 1024 * 1024 + 1)
    with pytest.raises(ValueError):
        asyncio.run(
            storage.put_private(
                access=OWNER,
                key=KEY,
                data=data,
                sha256=sha256(data).hexdigest(),
                media_type="image/png",
            )
        )
    assert not asyncio.run(storage.exists(access=OWNER, key=KEY))


@pytest.mark.parametrize("ttl", [0, -1, 301, True, 1.5])
def test_signed_download_expiry_cannot_exceed_bound(ttl: int) -> None:
    storage = MemoryEvidenceStorage()
    asyncio.run(
        storage.put_private(
            access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
        )
    )
    with pytest.raises(ValueError):
        asyncio.run(
            storage.create_download_url(access=OWNER, key=KEY, expires_seconds=ttl)
        )
