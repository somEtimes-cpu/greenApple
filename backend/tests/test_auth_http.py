import asyncio
import logging
from typing import Annotated

import httpx
import pytest
from conftest import SigningKey
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth import jwks
from app.auth.http import get_external_identity
from app.auth.identity import ExternalIdentity, IdentityProviderUnavailable
from app.auth.settings import AuthSettings
from app.main import create_app


@pytest.mark.parametrize("setting", ["AUTH_ISSUER", "AUTH_JWKS_URL"])
@pytest.mark.parametrize("host", ["localhost:54321", "127.0.0.1:54321", "idp.invalid"])
def test_startup_rejects_insecure_auth_environment(
    monkeypatch: pytest.MonkeyPatch, setting: str, host: str
) -> None:
    monkeypatch.setenv("AUTH_PROVIDER", "supabase")
    monkeypatch.setenv("AUTH_AUDIENCE", "authenticated")
    monkeypatch.setenv("AUTH_ISSUER", "https://idp.invalid/auth/v1")
    monkeypatch.setenv(
        "AUTH_JWKS_URL", "https://idp.invalid/auth/v1/.well-known/jwks.json"
    )
    path = "/auth/v1" if setting == "AUTH_ISSUER" else "/auth/v1/.well-known/jwks.json"
    monkeypatch.setenv(setting, f"http://{host}{path}")
    with pytest.raises(ValueError, match="^Invalid authentication configuration$"):
        with TestClient(create_app()):
            pytest.fail("insecure authentication must prevent startup")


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
    assert response.headers["cache-control"] == "no-store"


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


def test_startup_disables_unsanitized_server_access_logs(
    auth_settings: AuthSettings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="uvicorn.access")
    with TestClient(create_app(auth_settings=auth_settings)):
        logging.getLogger("uvicorn.access").info(
            "GET /test-identity?access_token=query-secret-sentinel"
        )
    assert "query-secret-sentinel" not in caplog.text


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


def test_inflight_http_timeout_returns_one_second_and_does_not_refetch(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        entered, release, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        deadlines: list[asyncio.Timeout] = []
        real_timeout = asyncio.timeout
        calls = 0

        def capture(delay: float) -> asyncio.Timeout:
            deadline = real_timeout(delay)
            task = asyncio.current_task()
            if task is not None and task.get_name() == "waiting-http":
                deadlines.append(deadline)
                waiting.set()
            return deadline

        monkeypatch.setattr(jwks, "timeout", capture)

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
                leader = asyncio.create_task(
                    client.get("/test-identity", headers=headers)
                )
                await entered.wait()
                waiter = asyncio.create_task(
                    client.get("/test-identity", headers=headers), name="waiting-http"
                )
                await waiting.wait()
                deadlines[0].reschedule(asyncio.get_running_loop().time() - 1)
                response = await waiter
                assert response.status_code == 503
                assert response.headers["retry-after"] == "1"
                assert not leader.done()
                release.set()
                assert (await leader).status_code == 200
                assert (
                    await client.get("/test-identity", headers=headers)
                ).status_code == 200
                assert calls == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("malformed", ["\ud800", "\udfff"])
@pytest.mark.parametrize("field", ["sub", "email", "full_name"])
def test_malformed_unicode_is_credential_error_or_ignored_metadata(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    field: str,
    malformed: str,
) -> None:
    values = {**claims}
    if field == "full_name":
        values["user_metadata"] = {"full_name": malformed, "name": "fallback"}
    else:
        values[field] = malformed
    app = protected_app(
        auth_settings,
        httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/test-identity",
            headers={"Authorization": "Bearer " + signing_keys[0].token(values)},
        )
    if field == "sub":
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_token"
    else:
        assert response.status_code == 200
        if field == "email":
            assert response.json()["email"] is None
        else:
            assert response.json()["display_name"] == "fallback"


@pytest.mark.parametrize(
    "operations",
    [
        ["encrypt"],
        ["decrypt"],
        ["wrapKey"],
        ["unwrapKey"],
        ["deriveKey"],
        ["deriveBits"],
        ["encrypt", "decrypt"],
        ["wrapKey", "unwrapKey"],
    ],
)
def test_encryption_operations_do_not_break_mixed_jwks(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    operations: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        now = [0.0]
        calls = 0
        encryption_key = {
            **signing_keys[0].jwk(),
            "kid": "encryption",
            "alg": "RSA-OAEP-256",
            "key_ops": operations,
        }
        del encryption_key["use"]

        def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            keys = [signing_keys[0].jwk()]
            if calls > 1:
                keys.append(encryption_key)
            return httpx.Response(200, json={"keys": keys})

        app = protected_app(auth_settings, httpx.MockTransport(respond))
        async with app.router.lifespan_context(app):
            monkeypatch.setattr(
                app.state.identity_verifier.cache, "monotonic", lambda: now[0]
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="https://test"
            ) as client:
                for instant in (0.0, 300.0):
                    now[0] = instant
                    response = await client.get(
                        "/test-identity",
                        headers={
                            "Authorization": "Bearer " + signing_keys[0].token(claims)
                        },
                    )
                    assert response.status_code == 200
                    assert response.json()["subject"] == "subject-sentinel"
            assert calls == 2

    asyncio.run(scenario())


@pytest.mark.parametrize("first_status", [200, 503])
def test_jwks_client_never_stores_or_resends_provider_cookies(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    monkeypatch: pytest.MonkeyPatch,
    first_status: int,
) -> None:
    async def scenario() -> None:
        now = [0.0]
        sent_cookies: list[str | None] = []

        def respond(request: httpx.Request) -> httpx.Response:
            sent_cookies.append(request.headers.get("cookie"))
            return httpx.Response(
                first_status if len(sent_cookies) == 1 else 200,
                json={"keys": [signing_keys[0].jwk()]},
                headers={"set-cookie": "provider_state=sentinel; Path=/; Secure"},
            )

        app = create_app(
            auth_settings=auth_settings, auth_transport=httpx.MockTransport(respond)
        )
        async with app.router.lifespan_context(app):
            cache = app.state.identity_verifier.cache
            monkeypatch.setattr(cache, "monotonic", lambda: now[0])
            if first_status == 503:
                with pytest.raises(IdentityProviderUnavailable):
                    await cache.get_key("rsa-a")
            else:
                assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            retained_after_first = list(app.state.auth_client.cookies.jar)
            now[0] = 300
            assert (await cache.get_key("rsa-a")).key_id == "rsa-a"
            assert sent_cookies == [None, None]
            assert retained_after_first == []
            assert list(app.state.auth_client.cookies.jar) == []

    asyncio.run(scenario())
