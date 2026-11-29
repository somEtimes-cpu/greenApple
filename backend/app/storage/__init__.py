"""Private evidence contract; callers supply fresh server-authorized membership."""

import re
from collections.abc import Sequence
from hashlib import sha256 as digest_sha256
from typing import Literal, Protocol
from uuid import UUID, uuid5

from app.auth.ledger import LedgerAccess, require_minimum_role

MAX_OBJECT_BYTES = 20 * 1024 * 1024
MAX_DOWNLOAD_TTL_SECONDS = 300
# "image" and "preview" are the stored copies; "archival", "processing" and "thumb"
# are the older three-copy layout, read and deleted until every file is converted.
EvidenceVariant = Literal[
    "original", "image", "preview", "archival", "processing", "thumb"
]
_PAGED: frozenset[EvidenceVariant] = frozenset({"image", "processing"})
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_KEY = re.compile(
    rf"ledgers/({_UUID})/evidence/{_UUID}/(original|image|preview|archival|processing|thumb)/{_UUID}"
)


class EvidenceObjectNotFound(Exception):
    """Missing or inaccessible evidence; no key or existence disclosure."""


class EvidenceHashMismatch(Exception):
    """Evidence bytes do not match the expected SHA-256."""


class EvidenceStorageUnavailable(Exception):
    """Private storage could not complete the operation safely."""


def evidence_key(
    *,
    access: LedgerAccess,
    bundle_id: UUID,
    file_id: UUID,
    variant: EvidenceVariant,
    page_number: int = 1,
) -> str:
    if type(page_number) is not int or not 1 <= page_number <= 20:
        raise EvidenceObjectNotFound
    if page_number != 1:
        if variant not in _PAGED:
            raise EvidenceObjectNotFound
        file_id = uuid5(file_id, f"{variant}.page.{page_number}")
    key = f"ledgers/{access.ledger_id}/evidence/{bundle_id}/{variant}/{file_id}"
    authorize_key(access=access, key=key)
    return key


def authorize_key(*, access: LedgerAccess, key: str, write: bool = False) -> None:
    validate_ledger_key(ledger_id=access.ledger_id, key=key)
    require_minimum_role(access=access, minimum_role="editor" if write else "viewer")


def validate_ledger_key(*, ledger_id: UUID, key: str) -> None:
    match = _KEY.fullmatch(key)
    if match is None or match[1] != str(ledger_id):
        raise EvidenceObjectNotFound


def verify_hash(data: bytes, expected: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise EvidenceHashMismatch
    if digest_sha256(data).hexdigest() != expected:
        raise EvidenceHashMismatch


def validate_put(*, data: bytes, sha256: str, media_type: str) -> None:
    if len(data) > MAX_OBJECT_BYTES:
        raise ValueError("Evidence object exceeds size limit")
    if media_type not in {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/heic",
        "application/pdf",
    }:
        raise ValueError("Unsupported evidence media type")
    verify_hash(data, sha256)


def validate_ttl(seconds: int) -> int:
    if type(seconds) is not int or not 1 <= seconds <= MAX_DOWNLOAD_TTL_SECONDS:
        raise ValueError("Invalid evidence download lifetime")
    return seconds


class EvidenceStorage(Protocol):
    async def put_private(
        self,
        *,
        access: LedgerAccess,
        key: str,
        data: bytes,
        sha256: str,
        media_type: str,
    ) -> None: ...
    async def get(self, *, access: LedgerAccess, key: str) -> bytes: ...
    async def exists(self, *, access: LedgerAccess, key: str) -> bool: ...
    async def delete(self, *, access: LedgerAccess, key: str) -> None: ...
    # Lifecycle maintenance only: caller proves committed deletion/absent ledger.
    async def delete_objects(self, *, ledger_id: UUID, keys: Sequence[str]) -> None: ...
    async def list_objects(
        self, *, cursor: str | None = None
    ) -> tuple[list[str], str | None]: ...
    async def create_download_url(
        self,
        *,
        access: LedgerAccess,
        key: str,
        expires_seconds: int | None = None,
    ) -> str: ...
    async def aclose(self) -> None: ...
