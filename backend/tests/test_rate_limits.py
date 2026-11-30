"""Real Redis admission plus real JWT boundaries, using synthetic identities only."""

import asyncio
import os
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from conftest import SigningKey
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.auth.settings import AuthSettings
from app.http import rate_limits
from app.main import create_app


@pytest.fixture(autouse=True)
def isolated_rate_limit_store(monkeypatch: pytest.MonkeyPatch) -> None:
    # Override the ordinary suite's store stub: this module exercises real Lua.
    monkeypatch.delenv("TRUSTED_PROXY", raising=False)


@pytest.fixture
def redis_store(monkeypatch: pytest.MonkeyPatch) -> Iterator[Redis]:
    url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not url:
        pytest.skip(
            "GREENAPPLE_TEST_REDIS_URL is required for rate limit integration tests"
        )
    parsed = urlsplit(url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.path not in {
        "/12",
        "/13",
        "/14",
        "/15",
    }:
        raise ValueError("Rate limit tests require a local dedicated test Redis DB")
    monkeypatch.setenv("REDIS_URL", url)
    prefix = "greenapple:test:rate:" + uuid4().hex
    monkeypatch.setattr(rate_limits, "KEY_PREFIX", prefix)
    with Redis.from_url(url, socket_timeout=2) as store:
        assert store.ping()
        yield store
        keys = list(store.scan_iter(prefix + ":*"))
        if keys:
            store.delete(*keys)


@pytest.fixture
def client(
    redis_store: Redis,
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
) -> Iterator[TestClient]:
    app = create_app(
        auth_settings=auth_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )

    async def accepted() -> dict[str, bool]:
        return {"ok": True}

    for name, dependency in (
        ("upload", rate_limits.limit_uploads),
        ("process", rate_limits.limit_processing),
        ("text", rate_limits.limit_text_proposals),
        ("write", rate_limits.limit_writes),
        ("auth", rate_limits.limit_auth_requests),
        ("export", rate_limits.limit_exports),
    ):
        app.add_api_route(
            f"/test/{name}",
            accepted,
            methods=["POST"],
            dependencies=[Depends(dependency)],
        )
    with TestClient(app, client=("192.0.2.1", 5000)) as running:
        store = app.state.rate_limit_store
        try:
            yield running
        finally:
            app.state.rate_limit_store = store


@pytest.fixture
def headers(token_for: Callable[..., str]) -> dict[str, str]:
    return {"Authorization": "Bearer " + token_for(subject="rate-user-a")}


@pytest.mark.parametrize(
    "operation", ["upload", "process", "text", "write", "auth", "export"]
)
def test_limit_retry_after_and_window_reset(
    operation: str,
    client: TestClient,
    redis_store: Redis,
    headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limits, "COST_WINDOWS", ((2, 60),))
    monkeypatch.setattr(rate_limits, "EXPORT_WINDOWS", ((2, 60),))
    monkeypatch.setattr(
        rate_limits, "WRITE_WINDOWS", ((2 if operation == "write" else 600, 60),)
    )
    monkeypatch.setattr(rate_limits, "AUTH_WINDOWS", ((2, 60),))
    path = f"/test/{operation}"
    assert client.post(path, headers=headers).status_code == 200
    assert client.post(path, headers=headers).status_code == 200
    denied = client.post(path, headers=headers)
    assert denied.status_code == 429
    assert denied.json() == {
        "error": {
            "code": "rate_limited",
            "message": "Too many requests. Try again later.",
            "details": {},
        }
    }
    assert 1 <= int(denied.headers["Retry-After"]) <= 60
    assert denied.headers["Cache-Control"] == "no-store"
    keys = list(redis_store.scan_iter(rate_limits.KEY_PREFIX + ":*"))
    for key in keys:
        if operation not in {"upload", "process", "text"} or b":writes:" not in key:
            assert redis_store.get(key) == b"2"
        assert 0 < redis_store.pttl(key) <= 60_000
        redis_store.pexpire(key, 1)
    time.sleep(0.01)
    assert client.post(path, headers=headers).status_code == 200


def test_daily_limit_survives_hourly_reset_and_groups_are_independent(
    client: TestClient, redis_store: Redis, headers: dict[str, str]
) -> None:
    assert client.post("/test/upload", headers=headers).status_code == 200
    key = next(redis_store.scan_iter(rate_limits.KEY_PREFIX + ":upload:*:86400"))
    redis_store.set(key, 300, ex=86400)
    hourly = next(redis_store.scan_iter(rate_limits.KEY_PREFIX + ":upload:*:3600"))
    redis_store.delete(hourly)
    denied = client.post("/test/upload", headers=headers)
    assert denied.status_code == 429
    assert 86390 <= int(denied.headers["Retry-After"]) <= 86400
    assert not redis_store.exists(hourly)
    for operation in ("process", "text", "write"):
        assert client.post(f"/test/{operation}", headers=headers).status_code == 200


def test_verified_user_isolation_and_token_rotation(
    client: TestClient,
    redis_store: Redis,
    headers: dict[str, str],
    token_for: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limits, "COST_WINDOWS", ((1, 3600),))
    assert client.post("/test/text", headers=headers).status_code == 200
    rotated = token_for(subject="rate-user-a", email="changed@example.invalid")
    spoofed = {
        "Authorization": "Bearer " + rotated,
        "X-User-Id": "rate-user-b",
        "X-Ledger-Id": str(uuid4()),
        "X-Forwarded-For": "203.0.113.10",
    }
    assert client.post("/test/text", headers=spoofed).status_code == 429
    other = {"Authorization": "Bearer " + token_for(subject="rate-user-b")}
    assert client.post("/test/text", headers=other).status_code == 200
    keys = list(redis_store.scan_iter(rate_limits.KEY_PREFIX + ":*"))
    assert all(b"rate-user" not in key and b"203.0.113" not in key for key in keys)


@pytest.mark.parametrize("trusted", [False, True])
def test_forwarded_ip_only_when_explicitly_trusted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, trusted: bool
) -> None:
    monkeypatch.setattr(rate_limits, "AUTH_WINDOWS", ((1, 60),))
    cast(FastAPI, client.app).state.trusted_proxy = trusted
    first = {"X-Forwarded-For": "203.0.113.1"}
    second = {"X-Forwarded-For": "203.0.113.2"}
    assert client.post("/test/auth", headers=first).status_code == 200
    assert client.post("/test/auth", headers=first).status_code == 429
    assert client.post("/test/auth", headers=second).status_code == (
        200 if trusted else 429
    )


@pytest.mark.parametrize(
    "forwarded",
    [
        [("X-Forwarded-For", "203.0.113.2, 203.0.113.3")],
        [("X-Forwarded-For", "not-an-ip")],
        [("X-Forwarded-For", "203.0.113.2"), ("X-Forwarded-For", "203.0.113.3")],
    ],
)
def test_invalid_proxy_headers_fall_back_to_peer(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    forwarded: list[tuple[str, str]],
) -> None:
    monkeypatch.setattr(rate_limits, "AUTH_WINDOWS", ((1, 60),))
    cast(FastAPI, client.app).state.trusted_proxy = True
    assert client.post("/test/auth").status_code == 200
    assert client.post("/test/auth", headers=forwarded).status_code == 429


def test_equivalent_ipv6_addresses_share_quota(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limits, "AUTH_WINDOWS", ((1, 60),))
    cast(FastAPI, client.app).state.trusted_proxy = True
    assert (
        client.post(
            "/test/auth", headers={"X-Forwarded-For": "2001:db8::1"}
        ).status_code
        == 200
    )
    response = client.post(
        "/test/auth", headers={"X-Forwarded-For": "2001:0db8:0:0:0:0:0:1"}
    )
    assert response.status_code == 429


@pytest.mark.parametrize("failure", ["missing", "connection", "timeout"])
def test_outage_policy_and_private_logs(
    client: TestClient,
    headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    store = AsyncMock()
    store.eval.side_effect = (
        TimeoutError("private-ip/token")
        if failure == "timeout"
        else RedisConnectionError("private-ip/token")
    )
    cast(FastAPI, client.app).state.rate_limit_store = (
        None if failure == "missing" else store
    )
    for operation in ("upload", "process", "text", "export"):
        response = client.post(f"/test/{operation}", headers=headers)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "rate_limit_unavailable"
        assert response.headers["Retry-After"] == "1"
    for operation in ("write", "auth"):
        assert client.post(f"/test/{operation}", headers=headers).status_code == 200
    assert '"mode":"closed"' in caplog.text and '"mode":"open"' in caplog.text
    for secret in ("private-ip", "token", "192.0.2.1", headers["Authorization"]):
        assert secret not in caplog.text


def test_redis_deadline(client: TestClient) -> None:
    async def stalled(*args: Any) -> int:
        await asyncio.sleep(10)
        return 0

    store = AsyncMock()
    store.eval.side_effect = stalled
    cast(FastAPI, client.app).state.rate_limit_store = store
    start = time.monotonic()
    assert client.post("/test/auth").status_code == 200
    assert time.monotonic() - start < 2


def test_atomic_parallel_boundary(
    client: TestClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limits, "COST_WINDOWS", ((10, 60), (20, 3600)))
    for _ in range(9):
        assert client.post("/test/text", headers=headers).status_code == 200
    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(
            pool.map(
                lambda _: client.post("/test/text", headers=headers).status_code,
                range(20),
            )
        )
    assert statuses.count(200) == 1
    assert statuses.count(429) == 19


def test_me_limits_before_invalid_auth_and_health_never_calls_store(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limits, "AUTH_WINDOWS", ((1, 60),))
    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me").status_code == 429
    store = AsyncMock()
    store.eval.side_effect = AssertionError("health called quota store")
    cast(FastAPI, client.app).state.rate_limit_store = store
    assert client.get("/health/live").status_code == 200
    # Readiness may fail for its own DB probe, but never invokes admission limits.
    assert client.get("/healthz").status_code in {200, 503}
    store.eval.assert_not_called()


def test_invalid_jwt_never_selects_user_quota(
    client: TestClient, redis_store: Redis
) -> None:
    response = client.post("/test/text", headers={"Authorization": "Bearer forged"})
    assert response.status_code == 401
    assert not list(redis_store.scan_iter(rate_limits.KEY_PREFIX + ":*"))


def test_all_production_write_routes_are_guarded_before_body_or_db(
    client: TestClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limits, "WRITE_WINDOWS", ((1, 60),))
    assert client.post("/test/write", headers=headers).status_code == 200
    schema = client.get("/openapi.json").json()
    checked = 0
    for path, operations in schema["paths"].items():
        if not path.startswith("/api/v1/"):
            continue
        for method in operations:
            if method not in {"post", "put", "patch", "delete"}:
                continue
            resolved = path
            for segment in path.split("/"):
                if segment.startswith("{"):
                    resolved = resolved.replace(segment, str(uuid4()))
            response = client.request(method, resolved, headers=headers)
            assert response.status_code == 429, (method, path, response.text)
            checked += 1
    assert checked == 40


@pytest.mark.parametrize(
    "path",
    ["/evidence/bundles", "/evidence/bundles/{id}/process", "/proposals"],
)
def test_production_cost_routes_fail_closed_before_work(
    client: TestClient, headers: dict[str, str], path: str
) -> None:
    cast(FastAPI, client.app).state.rate_limit_store = None
    response = client.post(
        f"/api/v1/ledgers/{uuid4()}" + path.replace("{id}", str(uuid4())),
        headers=headers,
        content=b"unparsed input",
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "rate_limit_unavailable"


def test_proxy_setting_and_launch_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert not rate_limits.trusted_proxy_enabled()
    monkeypatch.setenv("TRUSTED_PROXY", "true")
    assert rate_limits.trusted_proxy_enabled()
    monkeypatch.setenv("TRUSTED_PROXY", "typo")
    with pytest.raises(ValueError, match="Invalid trusted proxy"):
        rate_limits.trusted_proxy_enabled()
    root = Path(__file__).parents[2]
    caddy = (root / "deploy/Caddyfile").read_text()
    assert "header_up X-Forwarded-For {args[0]}" in caddy
    # Tailscale traffic keys on the peer; tunnel traffic on Cloudflare's client IP,
    # which only the unpublished tunnel listener accepts.
    assert ":80 {\n\timport app {http.request.remote.host}\n}" in caddy
    assert ":8081 {\n\timport app {http.request.header.Cf-Connecting-Ip}\n}" in caddy
    compose = (root / "deploy/docker-compose.prod.yml").read_text()
    assert ':80"' in compose and "8081" not in compose
    assert (
        'TRUSTED_PROXY: "true"' in (root / "deploy/docker-compose.prod.yml").read_text()
    )
    for file in ("backend/Dockerfile", "Makefile"):
        assert "--no-proxy-headers" in (root / file).read_text()


def test_export_quota_is_per_user_and_production_get_fails_closed(
    client: TestClient,
    headers: dict[str, str],
    token_for: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert rate_limits.EXPORT_WINDOWS == ((30, 3600),)
    monkeypatch.setattr(rate_limits, "EXPORT_WINDOWS", ((1, 3600),))
    assert client.post("/test/export", headers=headers).status_code == 200
    assert client.post("/test/export", headers=headers).status_code == 429
    other = {"Authorization": "Bearer " + token_for(subject="export-user-b")}
    assert client.post("/test/export", headers=other).status_code == 200
    path = f"/api/v1/ledgers/{uuid4()}/exports/transactions"
    assert client.get(path, headers=headers).status_code == 429
    cast(FastAPI, client.app).state.rate_limit_store = None
    assert client.get(path, headers=headers).status_code == 503
