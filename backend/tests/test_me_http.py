import asyncio
import json
import logging
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from conftest import SigningKey
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, insert, select, update
from sqlalchemy.exc import IntegrityError, OperationalError, TimeoutError
from sqlalchemy.orm import Session
from test_provisioning_postgres import counts

from app.auth.settings import AuthSettings
from app.http.errors import ApiError
from app.main import create_app
from app.models import Ledger, LedgerMembership, User
from app.provisioning import ProvisioningStateConflict, ProvisioningUnavailable
from app.provisioning import http as boundary
from app.provisioning.settings import ProvisioningSettings


@pytest.fixture
def me_client(
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    owned_rows: tuple[list[str], list[UUID]],
) -> Iterator[tuple[TestClient, dict[str, str]]]:
    claims["sub"] = owned_rows[0][0]
    claims["email"] = "email-sentinel@example.invalid"
    claims["user_metadata"] = {"full_name": "name-sentinel"}
    app = create_app(
        auth_settings=auth_settings,
        provisioning_settings=provisioning_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    with TestClient(app) as client:
        yield client, {"Authorization": "Bearer " + signing_keys[0].token(claims)}


def test_me_first_repeat_contract(
    me_client: tuple[TestClient, dict[str, str]], postgres_engine: Engine
) -> None:
    client, headers = me_client
    first = client.get("/api/v1/me", headers=headers)
    repeated = client.get("/api/v1/me", headers=headers)
    assert first.status_code == repeated.status_code == 200
    assert first.content == repeated.content
    assert first.headers["cache-control"] == "no-store"
    body = first.json()
    assert set(body) == {"user", "ledgers"}
    assert set(body["user"]) == {"id", "email", "display_name"}
    assert body["user"]["email"] == "email-sentinel@example.invalid"
    assert body["user"]["display_name"] == "name-sentinel"
    assert set(body["ledgers"][0]) == {
        "id",
        "name",
        "role",
        "base_currency",
        "timezone",
    }
    assert body["ledgers"][0]["role"] == "owner"
    assert counts(postgres_engine) == (1, 1, 1, 21)
    assert client.app.openapi()["paths"]["/api/v1/me"]["get"]["security"]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "kind,status,code",
    [
        ("missing", 401, "authentication_required"),
        ("basic", 401, "authentication_required"),
        ("duplicate", 400, "invalid_request"),
        ("malformed", 400, "invalid_request"),
        ("signature", 401, "invalid_token"),
        ("issuer", 401, "invalid_token"),
        ("audience", 401, "invalid_token"),
        ("expired", 401, "invalid_token"),
        ("query-cookie", 401, "authentication_required"),
        ("unavailable", 503, "identity_provider_unavailable"),
    ],
)
def test_me_bad_auth_never_opens_database(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    status: int,
    code: str,
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Bad authentication must not acquire a database connection")

    monkeypatch.setattr(Session, "connection", forbidden)
    if kind == "issuer":
        claims["iss"] = "https://other.example.invalid/auth/v1"
    if kind == "audience":
        claims["aud"] = "other"
    if kind == "expired":
        claims["exp"] = int(claims["iat"]) - 100  # type: ignore[call-overload]
    token = signing_keys[1 if kind == "signature" else 0].token(claims)
    headers = [("Authorization", "Bearer " + token)]
    if kind in {"missing", "query-cookie"}:
        headers = []
    if kind == "basic":
        headers = [("Authorization", "Basic ignored")]
    if kind == "duplicate":
        headers *= 2
    if kind == "malformed":
        headers = [("Authorization", "Bearer a b")]
    app = create_app(
        auth_settings=auth_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(503)
            if kind == "unavailable"
            else httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    with TestClient(app) as client:
        client.cookies.set("access_token", token)
        response = client.get(
            "/api/v1/me?access_token=" + token,
            headers=headers,
        )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["details"] == {}
    assert response.headers["cache-control"] == "no-store"
    if status in {400, 401}:
        assert response.headers["www-authenticate"].startswith("Bearer")
    else:
        assert (
            "www-authenticate" not in response.headers
            and "retry-after" in response.headers
        )


def test_me_client_identifiers_and_profile_claims_are_ignored(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    client, _ = me_client
    other_subject, other_user, other_ledger = (
        "other-subject",
        str(uuid4()),
        str(uuid4()),
    )
    claims["user_metadata"] = {
        "sub": other_subject,
        "user_id": other_user,
        "ledger_id": other_ledger,
        "role": "owner",
        "timezone": "UTC",
        "currency": "EUR",
    }
    headers = {
        "Authorization": "Bearer " + signing_keys[0].token(claims),
        "X-User-ID": other_user,
        "X-Ledger-ID": other_ledger,
    }
    response = client.request(
        "GET",
        "/api/v1/me",
        headers=headers,
        params={"sub": other_subject, "user_id": other_user, "ledger_id": other_ledger},
        json={"sub": other_subject, "user_id": other_user, "ledger_id": other_ledger},
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] != other_user
    assert response.json()["ledgers"][0]["timezone"] == "America/Chicago"
    assert response.json()["ledgers"][0]["base_currency"] == "USD"
    with postgres_engine.connect() as connection:
        assert connection.scalar(select(User.auth_subject)) == claims["sub"]
    encoded = headers["Authorization"].split(" ")[1].split(".")
    import base64

    payload = json.loads(base64.urlsafe_b64decode(encoded[1] + "=="))
    payload["sub"] = other_subject
    encoded[1] = (
        base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    )
    assert (
        client.get(
            "/api/v1/me", headers={"Authorization": "Bearer " + ".".join(encoded)}
        ).status_code
        == 401
    )
    assert counts(postgres_engine) == (1, 1, 1, 21)


def test_me_member_list_is_scoped(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    client, headers = me_client
    first = client.get("/api/v1/me", headers=headers).json()
    user_id = UUID(first["user"]["id"])
    unrelated, accessible = uuid4(), uuid4()
    owned_rows[1].extend([unrelated, accessible])
    with postgres_engine.begin() as connection:
        for ledger_id in [unrelated, accessible]:
            connection.execute(
                insert(Ledger).values(id=ledger_id, name="Shared", timezone="UTC")
            )
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=accessible, role="viewer"
            )
        )
    body = client.get("/api/v1/me", headers=headers).json()
    assert {r["id"] for r in body["ledgers"]} == {
        first["ledgers"][0]["id"],
        str(accessible),
    }
    assert (
        next(r["role"] for r in body["ledgers"] if r["id"] == str(accessible))
        == "viewer"
    )


@pytest.mark.parametrize(
    "error,status,code",
    [
        (ProvisioningStateConflict(), 409, "provisioning_state_conflict"),
        (ProvisioningUnavailable(), 503, "provisioning_unavailable"),
        (TimeoutError("credential-sentinel"), 503, "provisioning_unavailable"),
        (RuntimeError("credential-sentinel"), 500, "internal_error"),
        (
            IntegrityError(None, None, psycopg.IntegrityError("credential-sentinel")),
            500,
            "internal_error",
        ),
    ],
)
def test_me_conflict_and_availability_errors(
    me_client: tuple[TestClient, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
    code: str,
) -> None:
    client, headers = me_client

    def fail(**kwargs: Any) -> Any:
        raise error

    if isinstance(error, TimeoutError):
        monkeypatch.setattr(Session, "connection", lambda *args, **kwargs: fail())
    else:
        monkeypatch.setattr(boundary, "provision_me", fail)
    response = client.get("/api/v1/me", headers=headers)
    assert response.status_code == status and response.json()["error"]["code"] == code
    assert response.json()["error"]["details"] == {}
    assert response.headers["cache-control"] == "no-store"
    assert "www-authenticate" not in response.headers
    assert "credential-sentinel" not in response.text
    if status == 503:
        assert response.headers["retry-after"] == "1"


@pytest.mark.parametrize("committed", [False, True])
def test_me_commit_outcome_unknown_is_retryable(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    committed: bool,
) -> None:
    client, headers = me_client
    engine = client.app.state.provisioning_engine  # type: ignore[attr-defined]
    with caplog.at_level(logging.INFO):
        if committed:
            original_commit = engine.dialect.do_commit

            def commit(connection: Any) -> None:
                original_commit(connection)
                raise psycopg.OperationalError("connection-sentinel")

            with monkeypatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", commit)
                patch.setattr(engine.dialect, "is_disconnect", lambda *args: True)
                response = client.get("/api/v1/me", headers=headers)
        else:

            def before_commit(session: Session) -> None:
                raise OperationalError(
                    None, None, psycopg.errors.ConnectionFailure("connection-sentinel")
                )

            event.listen(Session, "before_commit", before_commit)
            try:
                response = client.get("/api/v1/me", headers=headers)
            finally:
                event.remove(Session, "before_commit", before_commit)
        assert response.status_code == 503
        assert counts(postgres_engine) == ((1, 1, 1, 21) if committed else (0, 0, 0, 0))
        assert not any(
            json.loads(r.message).get("outcome") == "created"
            for r in caplog.records
            if r.name == boundary.__name__
        )
        assert client.get("/api/v1/me", headers=headers).status_code == 200
    assert counts(postgres_engine) == (1, 1, 1, 21)


def test_me_errors_and_success_logs_are_private(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, headers = me_client
    with caplog.at_level(logging.INFO):
        for _ in range(2):
            assert client.get("/api/v1/me", headers=headers).status_code == 200
        with postgres_engine.begin() as connection:
            connection.execute(update(Ledger).values(timezone="credential-sentinel"))
        assert client.get("/api/v1/me", headers=headers).status_code == 409

        def fail(**kwargs: Any) -> Any:
            raise RuntimeError("validation-sentinel " + owned_rows[0][0])

        monkeypatch.setattr(boundary, "provision_me", fail)
        response = client.get("/api/v1/me", headers=headers)
        assert response.status_code == 500
    captured = caplog.text + response.text
    for sentinel in [
        owned_rows[0][0],
        "email-sentinel",
        "name-sentinel",
        "credential-sentinel",
        "validation-sentinel",
        headers["Authorization"],
    ]:
        assert sentinel not in captured
    events = [
        json.loads(r.message) for r in caplog.records if r.name == boundary.__name__
    ]
    assert [e["outcome"] for e in events] == [
        "created",
        "existing",
        "conflict",
        "internal_error",
    ]


def test_startup_is_lazy_and_closes_engine(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = ProvisioningSettings(
        database_url=SecretStr(
            "postgresql+psycopg://localhost/greenapple_unreachable_test"
        ),
        default_ledger_timezone="UTC",
    )
    app = create_app(auth_settings=auth_settings, provisioning_settings=settings)
    with TestClient(app) as client:
        engine = app.state.provisioning_engine

        def forbidden(*args: Any, **kwargs: Any) -> Any:
            pytest.fail("Liveness must not acquire connections")

        monkeypatch.setattr(engine, "connect", forbidden)
        disposed: list[bool] = []
        original_dispose = engine.dispose

        def dispose() -> None:
            disposed.append(True)
            original_dispose()

        monkeypatch.setattr(engine, "dispose", dispose)
        assert client.get("/health/live").status_code == 200
    assert disposed == [True] and app.state.auth_client.is_closed
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValueError, match="Invalid provisioning configuration"):
        with TestClient(create_app(auth_settings=auth_settings)):
            pass


def test_me_cancellation_propagates(
    me_client: tuple[TestClient, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers = me_client

    def cancelled(**kwargs: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(boundary, "provision_me", cancelled)
    with pytest.raises(BaseException) as caught:
        client.get("/api/v1/me", headers=headers)
    assert not isinstance(caught.value, ApiError)


def test_real_pool_checkout_timeout_is_private_503(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
) -> None:
    client, headers = me_client
    original_engine = client.app.state.provisioning_engine  # type: ignore[attr-defined]
    small_pool = create_engine(
        postgres_engine.url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0,
        hide_parameters=True,
        isolation_level="READ COMMITTED",
        connect_args={"connect_timeout": 5, "options": "-c timezone=UTC"},
    )
    client.app.state.provisioning_engine = small_pool  # type: ignore[attr-defined]
    try:
        with small_pool.connect():
            response = client.get("/api/v1/me", headers=headers)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "provisioning_unavailable"
            assert response.headers["retry-after"] == "1"
            assert counts(postgres_engine) == (0, 0, 0, 0)
        assert client.get("/api/v1/me", headers=headers).status_code == 200
    finally:
        client.app.state.provisioning_engine = original_engine  # type: ignore[attr-defined]
        small_pool.dispose()


def test_driver_acquisition_without_sqlstate_is_private_503(
    me_client: tuple[TestClient, dict[str, str]],
    postgres_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, headers = me_client
    engine = client.app.state.provisioning_engine  # type: ignore[attr-defined]

    def refused(*args: Any, **kwargs: Any) -> Any:
        raise psycopg.OperationalError("credential-sentinel")

    with monkeypatch.context() as patch:
        patch.setattr(engine.dialect, "connect", refused)
        response = client.get("/api/v1/me", headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provisioning_unavailable"
    assert "credential-sentinel" not in response.text
    assert counts(postgres_engine) == (0, 0, 0, 0)
    assert client.get("/api/v1/me", headers=headers).status_code == 200
