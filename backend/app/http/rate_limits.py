"""Route admission budgets shared across API processes through private Redis."""

import asyncio
import hashlib
import json
import logging
import os
from ipaddress import ip_address
from typing import Annotated, cast

from fastapi import Depends, Request
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from app.auth.http import get_external_identity
from app.auth.identity import ExternalIdentity
from app.http.errors import ApiError

logger = logging.getLogger(__name__)
KEY_PREFIX = "pei:rate:v1"
# (admissions, seconds); see docs/specs/2026-11-01-pei-100-rate-limiting-design.md.
COST_WINDOWS = ((60, 3600), (300, 86400))
WRITE_WINDOWS = ((600, 60),)
AUTH_WINDOWS = ((60, 60),)
EXPORT_WINDOWS = ((30, 3600),)

_ADMIT = """
local retry = 0
for i, key in ipairs(KEYS) do
    local count = tonumber(redis.call('GET', key) or '0')
    if count >= tonumber(ARGV[2*i-1]) then
        retry = math.max(retry, redis.call('PTTL', key), 1)
    end
end
if retry > 0 then return math.ceil(retry / 1000) end
for i, key in ipairs(KEYS) do
    if redis.call('INCR', key) == 1 then
        redis.call('EXPIRE', key, ARGV[2*i])
    end
end
return 0
"""


def create_store() -> Redis | None:
    url = os.environ.get("REDIS_URL")
    if not url:
        return None
    try:
        return Redis.from_url(
            url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            retry=Retry(NoBackoff(), 0),
            max_connections=50,
        )
    except ValueError:
        raise ValueError("Invalid rate limit configuration") from None


def trusted_proxy_enabled() -> bool:
    value = os.environ.get("TRUSTED_PROXY", "false").lower()
    if value not in {"true", "false"}:
        raise ValueError("Invalid trusted proxy configuration")
    return value == "true"


def _client_ip(request: Request) -> str:
    if request.app.state.trusted_proxy:
        forwarded = request.headers.getlist("x-forwarded-for")
        if len(forwarded) == 1:
            try:
                return str(ip_address(forwarded[0].strip()))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


def _user_key(identity: ExternalIdentity) -> str:
    return json.dumps([identity.issuer, identity.subject], separators=(",", ":"))


async def _check(
    request: Request,
    *,
    group: str,
    principal: str,
    windows: tuple[tuple[int, int], ...],
    fail_closed: bool = False,
) -> None:
    digest = hashlib.sha256(principal.encode()).hexdigest()
    keys = [f"{KEY_PREFIX}:{group}:{digest}:{seconds}" for _, seconds in windows]
    args = [value for window in windows for value in window]
    try:
        async with asyncio.timeout(1):
            store = cast(Redis | None, request.app.state.rate_limit_store)
            if store is None:
                raise RedisError
            retry_after = int(await store.eval(_ADMIT, len(keys), *keys, *args))
    except (RedisError, TimeoutError):
        logger.warning(
            '{"event":"rate_limit_unavailable","group":"%s","mode":"%s"}',
            group,
            "closed" if fail_closed else "open",
        )
        if fail_closed:
            raise ApiError(
                503,
                "rate_limit_unavailable",
                "Temporarily unavailable. Try again later.",
            ) from None
        return
    if retry_after:
        error = ApiError(429, "rate_limited", "Too many requests. Try again later.")
        error.headers = {"Retry-After": str(retry_after)}
        raise error


async def limit_auth_requests(request: Request) -> None:
    await _check(
        request, group="auth", principal=_client_ip(request), windows=AUTH_WINDOWS
    )


async def limit_writes(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> None:
    await _check(
        request, group="writes", principal=_user_key(identity), windows=WRITE_WINDOWS
    )


async def limit_uploads(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
    writes: Annotated[None, Depends(limit_writes)],
) -> None:
    await _check(
        request,
        group="upload",
        principal=_user_key(identity),
        windows=COST_WINDOWS,
        fail_closed=True,
    )


async def limit_processing(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
    writes: Annotated[None, Depends(limit_writes)],
) -> None:
    await _check(
        request,
        group="process",
        principal=_user_key(identity),
        windows=COST_WINDOWS,
        fail_closed=True,
    )


async def limit_text_proposals(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
    writes: Annotated[None, Depends(limit_writes)],
) -> None:
    await _check(
        request,
        group="text",
        principal=_user_key(identity),
        windows=COST_WINDOWS,
        fail_closed=True,
    )


async def limit_exports(
    request: Request,
    identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
) -> None:
    await _check(
        request,
        group="export",
        principal=_user_key(identity),
        windows=EXPORT_WINDOWS,
        fail_closed=True,
    )
