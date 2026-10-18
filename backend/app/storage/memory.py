"""In-memory contract fake; synthetic URLs never resolve to a download service."""

from uuid import uuid4

from app.auth.ledger import LedgerAccess
from app.storage import (
    EvidenceObjectNotFound,
    authorize_key,
    validate_put,
    validate_ttl,
    verify_hash,
)


class MemoryEvidenceStorage:
    def __init__(self, *, download_ttl_seconds: int = 300) -> None:
        self._ttl = validate_ttl(download_ttl_seconds)
        self._objects: dict[str, tuple[bytes, str]] = {}

    async def put_private(
        self,
        *,
        access: LedgerAccess,
        key: str,
        data: bytes,
        sha256: str,
        media_type: str,
    ) -> None:
        authorize_key(access=access, key=key, write=True)
        validate_put(data=data, sha256=sha256, media_type=media_type)
        self._objects[key] = (data, sha256)

    async def get(self, *, access: LedgerAccess, key: str) -> bytes:
        authorize_key(access=access, key=key)
        if key not in self._objects:
            raise EvidenceObjectNotFound
        data, digest = self._objects[key]
        verify_hash(data, digest)
        return data

    async def exists(self, *, access: LedgerAccess, key: str) -> bool:
        authorize_key(access=access, key=key)
        return key in self._objects

    async def delete(self, *, access: LedgerAccess, key: str) -> None:
        authorize_key(access=access, key=key, write=True)
        self._objects.pop(key, None)

    async def create_download_url(
        self,
        *,
        access: LedgerAccess,
        key: str,
        expires_seconds: int | None = None,
    ) -> str:
        authorize_key(access=access, key=key)
        ttl = validate_ttl(self._ttl if expires_seconds is None else expires_seconds)
        if key not in self._objects:
            raise EvidenceObjectNotFound
        return f"https://evidence.invalid/{key}?X-Amz-Expires={ttl}&token={uuid4()}"

    async def aclose(self) -> None:
        pass
