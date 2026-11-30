import asyncio
import os
import time
from collections.abc import Iterator
from unittest.mock import AsyncMock, Mock
from urllib.parse import urlsplit

import pytest
from conftest import _checked_test_database_url
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.settings import AuthSettings
from app.main import create_app
from app.provisioning.settings import ProvisioningSettings


def test_liveness_is_available_without_external_services(
    auth_settings: AuthSettings,
) -> None:
    with TestClient(create_app(auth_settings=auth_settings)) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}


@pytest.fixture
def dependencies(monkeypatch: pytest.MonkeyPatch) -> tuple[AsyncMock, AsyncMock]:
    database = AsyncMock()
    database.__aenter__.return_value = database
    monkeypatch.setattr(
        "app.health.AsyncConnection.connect", AsyncMock(return_value=database)
    )
    redis = AsyncMock()
    redis.__aenter__.return_value = redis
    redis.ping.return_value = True
    monkeypatch.setattr("app.health.Redis.from_url", Mock(return_value=redis))
    monkeypatch.setenv("REDIS_URL", "redis://private-sentinel@localhost:6379/15")
    return database, redis


@pytest.fixture
def health_client(auth_settings: AuthSettings) -> Iterator[TestClient]:
    with TestClient(create_app(auth_settings=auth_settings)) as client:
        yield client


@pytest.mark.parametrize("authorization", [None, "Bearer invalid"])
def test_readiness_is_public_and_minimal(
    dependencies: tuple[AsyncMock, AsyncMock],
    health_client: TestClient,
    authorization: str | None,
) -> None:
    headers = {"Authorization": authorization} if authorization else {}
    response = health_client.get("/healthz", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "application/json"
    assert "server" not in response.headers
    database, redis = dependencies
    database.__aenter__.assert_awaited_once()
    redis.ping.assert_awaited_once_with()
    database.__aexit__.assert_awaited_once()
    redis.__aexit__.assert_awaited_once()
    assert not create_app().openapi()["paths"]["/healthz"]["get"].get("security")


@pytest.mark.parametrize("dependency", ["connect", "redis", "config"])
def test_readiness_failure_hides_all_dependency_details(
    dependencies: tuple[AsyncMock, AsyncMock],
    health_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    dependency: str,
) -> None:
    _, redis = dependencies
    failure = RuntimeError("private-sentinel password=secret host=db version=17")
    if dependency == "connect":
        monkeypatch.setattr(
            "app.health.AsyncConnection.connect", AsyncMock(side_effect=failure)
        )
    elif dependency == "redis":
        redis.ping.side_effect = failure
    else:
        monkeypatch.delenv("REDIS_URL")
    response = health_client.get("/healthz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert response.headers["cache-control"] == "no-store"
    assert "private-sentinel" not in str(response.headers) + response.text + caplog.text
    assert health_client.get("/health/live").json() == {"status": "ok"}


def test_negative_ping_is_unavailable(
    dependencies: tuple[AsyncMock, AsyncMock], health_client: TestClient
) -> None:
    dependencies[1].ping.return_value = False
    assert health_client.get("/healthz").status_code == 503


@pytest.mark.parametrize("dependency", ["database", "redis"])
def test_readiness_deadline_cancels_stalled_io(
    dependencies: tuple[AsyncMock, AsyncMock],
    health_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    dependency: str,
) -> None:
    cancelled: list[bool] = []

    async def stalled(*args: object, **kwargs: object) -> None:
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.append(True)

    if dependency == "database":
        monkeypatch.setattr(
            "app.health.AsyncConnection.connect", AsyncMock(side_effect=stalled)
        )
    else:
        dependencies[1].ping.side_effect = stalled
    started = time.monotonic()
    response = health_client.get("/healthz")
    assert time.monotonic() - started < 5
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert cancelled == [True]


def test_readiness_with_real_postgres_and_redis(
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = os.environ.get("GREENAPPLE_TEST_DATABASE_URL")
    redis_url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not database_url or not redis_url:
        pytest.skip("GREENAPPLE_TEST_DATABASE_URL/REDIS_URL are required for readiness")
    parsed = urlsplit(redis_url)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.path not in {
        "/12",
        "/13",
        "/14",
        "/15",
    }:
        raise ValueError("Readiness test requires a local dedicated test Redis DB")
    monkeypatch.setenv("REDIS_URL", redis_url)
    provisioning_settings = ProvisioningSettings(
        database_url=SecretStr(_checked_test_database_url(database_url)),
        default_ledger_timezone="UTC",
    )
    with TestClient(
        create_app(
            auth_settings=auth_settings, provisioning_settings=provisioning_settings
        )
    ) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
