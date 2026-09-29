import asyncio
import logging
from typing import Annotated

import httpx
import pytest
from conftest import SigningKey
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth.http import get_external_identity
from app.auth.identity import ExternalIdentity
from app.auth.settings import AuthSettings
from app.main import create_app


def protected_app(
    settings: AuthSettings, transport: httpx.AsyncBaseTransport
) -> FastAPI:
    app = create_app(auth_settings=settings, auth_transport=transport)

    @app.get("/test-identity")
    async def identity(
        identity: Annotated[ExternalIdentity, Depends(get_external_identity)],
    ) -> ExternalIdentity:
        return identity

    return app


@pytest.mark.parametrize(
    "headers,status,code",
    [
        ([], 401, "authentication_required"),
        ([("Authorization", "Basic abc")], 401, "authentication_required"),
        ([("Authorization", "Bearer")], 400, "invalid_request"),
        ([("Authorization", "Bearer a b")], 400, "invalid_request"),
        ([("Authorization", "Bearer a,b")], 400, "invalid_request"),
        ([("Authorization", "Bearer\ta")], 400, "invalid_request"),
        ([("Authorization", "Bearer a\x7fb")], 400, "invalid_request"),
        (
            [("Authorization", "Bearer a"), ("Authorization", "Bearer a")],
            400,
            "invalid_request",
        ),
        ([("Authorization", "Bearer a.b.c")], 401, "invalid_token"),
        ([("Authorization", "Bearer " + "a" * 16385)], 400, "invalid_request"),
    ],
)
def test_raw_bearer_error_contract(
    auth_settings: AuthSettings,
    headers: list[tuple[str, str]],
    status: int,
    code: str,
) -> None:
    def forbidden(_: httpx.Request) -> httpx.Response:
        raise AssertionError("invalid requests must not fetch")

    app = protected_app(auth_settings, httpx.MockTransport(forbidden))
    with TestClient(app) as client:
        response = client.get("/test-identity?access_token=ignored", headers=headers)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["details"] == {}
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_http_identity_lifecycle_and_openapi(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    calls = 0

    def respond(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

    app = protected_app(auth_settings, httpx.MockTransport(respond))
    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        assert calls == 0
        for _ in range(2):
            response = client.get(
                "/test-identity",
                headers={"Authorization": "bEaReR   " + signing_keys[0].token(claims)},
            )
            assert response.status_code == 200
            assert response.json()["subject"] == "subject-sentinel"
        assert calls == 1
        schema = app.openapi()
        assert schema["paths"]["/test-identity"]["get"]["security"]
        assert not schema["paths"]["/health/live"]["get"].get("security")
        outbound = app.state.auth_client
    assert outbound.is_closed
    with TestClient(app) as client:
        assert (
            client.get(
                "/test-identity",
                headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
            ).status_code
            == 200
        )
    assert calls == 2


@pytest.mark.parametrize(
    "failure,status", [("empty", 503), ("network", 503), ("defect", 500)]
)
def test_provider_errors_are_distinct_and_private(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    failure: str,
    status: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    def respond(_: httpx.Request) -> httpx.Response:
        if failure == "network":
            raise httpx.ConnectError("secret-exception-sentinel")
        if failure == "defect":
            raise RuntimeError("secret-exception-sentinel")
        return httpx.Response(200, json={"keys": []})

    token = signing_keys[0].token({**claims, "email": "email-sentinel"})
    app = protected_app(auth_settings, httpx.MockTransport(respond))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/test-identity", headers={"Authorization": "Bearer " + token}
        )
    assert response.status_code == status
    assert response.json()["error"]["code"] == (
        "identity_provider_unavailable" if status == 503 else "internal_error"
    )
    assert "www-authenticate" not in response.headers
    if status == 503:
        assert 1 <= int(response.headers["retry-after"]) <= 30
    for secret in (
        token,
        "subject-sentinel",
        "email-sentinel",
        "rsa-a",
        "secret-exception-sentinel",
    ):
        assert secret not in caplog.text and secret not in response.text


def test_startup_validation_is_lazy_and_sanitized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in AuthSettings.model_fields:
        monkeypatch.delenv(f"AUTH_{key.upper()}", raising=False)
    monkeypatch.setenv("AUTH_ISSUER", "secret-config-sentinel")
    app = create_app()
    with pytest.raises(ValueError) as error:
        with TestClient(app):
            pass
    assert "secret-config-sentinel" not in str(error.value)


def test_http_request_cancellation_propagates_without_500(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})

        app = protected_app(auth_settings, httpx.MockTransport(respond))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="https://test"
            ) as client:
                headers = {"Authorization": "Bearer " + signing_keys[0].token(claims)}
                request = asyncio.create_task(
                    client.get("/test-identity", headers=headers)
                )
                await entered.wait()
                request.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await request
                release.set()
                response = await client.get("/test-identity", headers=headers)
                assert response.status_code == 200 and calls == 1
        assert "internal_error" not in caplog.text

    asyncio.run(scenario())
