"""Bounded, process-local JWKS snapshots and single-flight refresh."""

import asyncio
import json
import logging
import math
import time
from asyncio import timeout
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.identity import AuthenticationError, IdentityProviderUnavailable
from app.auth.settings import AuthSettings

logger = logging.getLogger(__name__)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _parse_keys(body: bytes, algorithms: frozenset[str]) -> Mapping[str, jwt.PyJWK]:
    document = json.loads(body, object_pairs_hook=_unique_object)
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("invalid JWKS")
    if len(document["keys"]) > 16:
        raise ValueError("too many keys")
    keys: dict[str, jwt.PyJWK] = {}
    for item in document["keys"]:
        if not isinstance(item, dict):
            raise ValueError("invalid key")
        if item.get("kty") not in ("RSA", "EC") or item.get("use", "sig") == "enc":
            continue
        operations = item.get("key_ops")
        # With no use hint, valid encryption-only operations still exclude a key.
        if (
            "use" not in item
            and isinstance(operations, list)
            and operations
            and all(
                isinstance(op, str)
                and op
                in {
                    "encrypt",
                    "decrypt",
                    "wrapKey",
                    "unwrapKey",
                    "deriveKey",
                    "deriveBits",
                }
                for op in operations
            )
            and len(set(operations)) == len(operations)
        ):
            continue
        algorithm = "RS256" if item["kty"] == "RSA" else "ES256"
        kid = item.get("kid")
        if (
            not isinstance(kid, str)
            or not kid.strip()
            or len(kid) > 128
            or item.get("use", "sig") != "sig"
            or item.get("alg", algorithm) != algorithm
            or any(
                field in item for field in ("d", "p", "q", "dp", "dq", "qi", "oth", "k")
            )
            or ("key_ops" in item and item["key_ops"] != ["verify"])
        ):
            raise ValueError("invalid eligible key")
        if algorithm == "ES256" and item.get("crv") != "P-256":
            raise ValueError("invalid curve")
        if algorithm == "RS256":
            if not isinstance(item.get("n"), str) or len(item["n"]) > 684:
                raise ValueError("invalid modulus")
        key = jwt.PyJWK(item, algorithm=algorithm)
        if (
            isinstance(key.key, rsa.RSAPublicKey)
            and not 2048 <= key.key.key_size <= 4096
        ):
            raise ValueError("invalid RSA size")
        if algorithm not in algorithms:
            continue
        if kid in keys:
            raise ValueError("ambiguous key")
        keys[kid] = key
    if not keys:
        raise ValueError("no eligible keys")
    return MappingProxyType(keys)


@dataclass(frozen=True)
class _Snapshot:
    keys: Mapping[str, jwt.PyJWK]
    generation: int
    expires_at: float


class JwksCache:
    def __init__(
        self,
        settings: AuthSettings,
        client: httpx.AsyncClient,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.client = client
        self.monotonic = monotonic
        self._snapshot: _Snapshot | None = None
        self._task: asyncio.Task[_Snapshot] | None = None
        self._lock = asyncio.Lock()
        self._next_attempt = 0.0
        self._last_success = False
        self._generation = 0
        self._closed = False

    def _unavailable(self) -> IdentityProviderUnavailable:
        # A pending first attempt has no cooldown: retry in one second.
        remaining = math.ceil(self._next_attempt - self.monotonic())
        return IdentityProviderUnavailable(
            max(1, min(self.settings.jwks_refresh_cooldown_seconds, remaining))
        )

    async def get_key(self, kid: str) -> jwt.PyJWK:
        async with self._lock:
            if self._closed:
                raise self._unavailable()
            snapshot = self._snapshot
            fresh = snapshot is not None and self.monotonic() < snapshot.expires_at
            if fresh and snapshot is not None and kid in snapshot.keys:
                return snapshot.keys[kid]
            task = self._task
            if task is None:
                if self.monotonic() < self._next_attempt:
                    if self._last_success and fresh:
                        raise AuthenticationError()
                    raise self._unavailable()
                task = asyncio.create_task(self._refresh(), name="jwks-refresh")
                self._task = task
                task.add_done_callback(self._observe)
        try:
            async with timeout(self.settings.jwks_timeout_seconds):
                snapshot = await asyncio.shield(task)
        except TimeoutError:
            raise self._unavailable() from None
        # Cancellation is deliberately not caught: it belongs to the caller.
        if self.monotonic() >= snapshot.expires_at:
            raise self._unavailable()
        if kid not in snapshot.keys:
            raise AuthenticationError()
        return snapshot.keys[kid]

    @staticmethod
    def _observe(task: asyncio.Task[_Snapshot]) -> None:
        # Retrieve failures even when all waiting requests have gone away.
        if not task.cancelled():
            task.exception()

    async def _refresh(self) -> _Snapshot:
        self._last_success = False
        try:
            async with timeout(self.settings.jwks_timeout_seconds):
                deadline = (
                    asyncio.get_running_loop().time()
                    + self.settings.jwks_timeout_seconds
                )
                async with self.client.stream(
                    "GET",
                    self.settings.jwks_url,
                    headers={"Accept-Encoding": "identity"},
                    follow_redirects=False,
                    timeout=httpx.Timeout(
                        self.settings.jwks_timeout_seconds,
                        connect=self.settings.jwks_connect_timeout_seconds,
                    ),
                ) as response:
                    if (
                        response.status_code != 200
                        or response.headers.get("content-encoding", "identity")
                        != "identity"
                    ):
                        raise ValueError("unusable JWKS response")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > 65536:
                            raise ValueError("JWKS too large")
                        body.extend(chunk)
                    try:
                        keys = _parse_keys(
                            bytes(body), self.settings.allowed_algorithms
                        )
                    except (TypeError, KeyError, RecursionError, OverflowError):
                        raise ValueError("malformed JWKS") from None
                    if asyncio.get_running_loop().time() >= deadline:
                        raise TimeoutError()
            self._generation += 1
            snapshot = _Snapshot(
                keys,
                self._generation,
                self.monotonic() + self.settings.jwks_ttl_seconds,
            )
            self._snapshot = snapshot
            self._last_success = True
            return snapshot
        except (
            httpx.HTTPError,
            TimeoutError,
            ValueError,
            jwt.PyJWTError,
        ):
            logger.warning('{"event":"jwks_refresh_unavailable","provider":"supabase"}')
            raise IdentityProviderUnavailable(
                self.settings.jwks_refresh_cooldown_seconds
            ) from None
        except Exception:
            logger.error(
                '{"event":"jwks_refresh_internal_error","provider":"supabase"}'
            )
            raise
        finally:
            self._next_attempt = (
                self.monotonic() + self.settings.jwks_refresh_cooldown_seconds
            )
            self._task = None

    async def aclose(self) -> None:
        self._closed = True
        task = self._task
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                # Only suppress the cancellation we requested for this owned task.
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
            except Exception:
                pass  # Already recorded safely by _refresh and observed by callback.
