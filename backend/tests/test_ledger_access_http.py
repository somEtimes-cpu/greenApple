import asyncio
import base64
import json
import logging
import subprocess
import sys
from collections.abc import Callable, Iterator
from itertools import product
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from conftest import SigningKey
from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, delete, event, insert, update
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session
from test_ledger_access_postgres import member, snapshot

from app.auth import ledger_http
from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerAccess,
    LedgerAuthorizationUnavailable,
    LedgerNotFound,
    Role,
    require_minimum_role,
)
from app.auth.ledger_http import require_ledger_role
from app.auth.settings import AuthSettings
from app.http.errors import ApiError
from app.main import create_app
from app.models import Ledger, LedgerMembership
from app.provisioning.settings import ProvisioningSettings

NOT_FOUND = {"error": {"code": "not_found", "message": "Not found.", "details": {}}}


def add_ledger_probes(app: FastAPI) -> None:
    app.state.ledger_probe_calls = []

    def record(access: LedgerAccess, response: Response) -> LedgerAccess:
        response.headers["Cache-Control"] = "no-store"
        app.state.ledger_probe_calls.append(access)
        return access

    @app.get("/_test/ledgers/{ledger_id}/viewer")
    def viewer(
        response: Response,
        access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
    ) -> LedgerAccess:
        return record(access, response)

    @app.get("/_test/ledgers/{ledger_id}/editor")
    def editor(
        response: Response,
        access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))],
    ) -> LedgerAccess:
        return record(access, response)

    @app.get("/_test/ledgers/{ledger_id}/owner")
    def owner(
        response: Response,
        access: Annotated[LedgerAccess, Depends(require_ledger_role("owner"))],
    ) -> LedgerAccess:
        return record(access, response)

    @app.get("/_test/ledgers/{ledger_id}/mixed")
    def mixed(
        response: Response,
        view: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
        access: Annotated[LedgerAccess, Depends(require_ledger_role("owner"))],
    ) -> LedgerAccess:
        assert view is access
        return record(access, response)


def probe_app(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    provisioning_settings: ProvisioningSettings | None = None,
    *,
    unavailable: bool = False,
) -> FastAPI:
    app = create_app(
        auth_settings=auth_settings,
        provisioning_settings=provisioning_settings,
        auth_transport=httpx.MockTransport(
            lambda _: httpx.Response(503)
            if unavailable
            else httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
        ),
    )
    add_ledger_probes(app)
    return app


@pytest.fixture
def ledger_client(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    provisioning_settings: ProvisioningSettings,
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> Iterator[tuple[TestClient, dict[str, str], UUID, UUID]]:
    subject, user_id, ledger_id = member(provisioning_engine, owned_rows)
    claims["sub"] = subject
    claims["email"] = "metadata-sentinel@example.invalid"
    claims["user_metadata"] = {"full_name": "name-sentinel"}
    with TestClient(
        probe_app(auth_settings, signing_keys, provisioning_settings)
    ) as client:
        yield (
            client,
            {"Authorization": "Bearer " + signing_keys[0].token(claims)},
            user_id,
            ledger_id,
        )


@pytest.mark.parametrize(
    "kind,status,code,challenge",
    [
        ("missing", 401, "authentication_required", "Bearer"),
        ("invalid", 401, "invalid_token", 'Bearer error="invalid_token"'),
        ("expired", 401, "invalid_token", 'Bearer error="invalid_token"'),
        ("duplicate", 400, "invalid_request", 'Bearer error="invalid_request"'),
        ("malformed", 400, "invalid_request", 'Bearer error="invalid_request"'),
        ("outage", 503, "identity_provider_unavailable", None),
    ],
)
def test_authentication_precedes_ledger_parsing_and_database(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    status: int,
    code: str,
    challenge: str | None,
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Authentication rejection must precede authorization checkout")

    monkeypatch.setattr(Session, "connection", forbidden)
    if kind == "expired":
        claims["exp"] = 1
    headers = [("Authorization", "Bearer " + signing_keys[0].token(claims))]
    if kind == "missing":
        headers = []
    elif kind == "invalid":
        headers = [("Authorization", "Bearer a.b.c")]
    elif kind == "duplicate":
        headers *= 2
    elif kind == "malformed":
        headers = [("Authorization", "Bearer a b")]
    app = probe_app(auth_settings, signing_keys, unavailable=kind == "outage")
    with TestClient(app) as client:
        response = client.get("/_test/ledgers/private-sentinel/viewer", headers=headers)
    assert response.status_code == status
    message = (
        "Identity verification unavailable."
        if kind == "outage"
        else "Authentication required or invalid."
    )
    assert response.json() == {
        "error": {"code": code, "message": message, "details": {}}
    }
    assert response.headers.get("www-authenticate") == challenge
    assert response.headers["cache-control"] == "no-store"
    assert app.state.ledger_probe_calls == []


@pytest.mark.parametrize(
    "target",
    [
        "bad-hex",
        "00000000-0000-0000-0000-00000000000z",
        " 00000000-0000-0000-0000-000000000000",
        "{00000000-0000-0000-0000-000000000000}",
        "urn:uuid:00000000-0000-0000-0000-000000000000",
        "00000000000000000000000000000000",
        "x' OR 1=1 --",
        "x" * 4096,
    ],
)
def test_uuid_policy_rejects_before_checkout(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    target: str,
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Malformed target must not acquire a connection")

    monkeypatch.setattr(Session, "connection", forbidden)
    app = probe_app(auth_settings, signing_keys)
    with TestClient(app) as client:
        response = client.get(
            f"/_test/ledgers/{target}/viewer",
            headers={"Authorization": "Bearer " + signing_keys[0].token(claims)},
        )
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert response.headers["cache-control"] == "no-store"
    assert app.state.ledger_probe_calls == []


def test_uuid_policy_and_nonrevealing_not_found(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    client, headers, user_id, ledger_id = ledger_client
    for target in (str(ledger_id), str(ledger_id).upper()):
        response = client.get(f"/_test/ledgers/{target}/viewer", headers=headers)
        assert response.status_code == 200 and response.json()["ledger_id"] == str(
            ledger_id
        )
        assert response.headers["cache-control"] == "no-store"
    foreign = uuid4()
    owned_rows[1].append(foreign)
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(Ledger).values(id=foreign, name="Private", timezone="UTC")
        )
    errors = [
        client.get(f"/_test/ledgers/{target}/viewer", headers=headers)
        for target in (UUID(int=0), uuid4(), foreign)
    ]
    with provisioning_engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.user_id == user_id,
                LedgerMembership.ledger_id == ledger_id,
            )
        )
    errors.append(client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers))
    unknown = {
        "Authorization": "Bearer "
        + signing_keys[0].token({**claims, "sub": str(uuid4())})
    }
    errors.append(client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=unknown))
    assert len({response.content for response in errors}) == 1
    for response in errors:
        assert response.status_code == 404 and response.json() == NOT_FOUND
        assert response.headers["cache-control"] == "no-store"
        assert "www-authenticate" not in response.headers
        assert "retry-after" not in response.headers


@pytest.mark.parametrize(
    "stored,minimum", product(("viewer", "editor", "owner"), repeat=2)
)
def test_http_role_matrix_and_dependency_reuse(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    stored: str,
    minimum: str,
) -> None:
    client, headers, user_id, ledger_id = ledger_client
    with provisioning_engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.user_id == user_id,
                LedgerMembership.ledger_id == ledger_id,
            )
            .values(role=stored)
        )
    allowed = {
        ("viewer", "viewer"),
        ("editor", "viewer"),
        ("editor", "editor"),
        ("owner", "viewer"),
        ("owner", "editor"),
        ("owner", "owner"),
    }
    response = client.get(f"/_test/ledgers/{ledger_id}/{minimum}", headers=headers)
    assert response.status_code == (200 if (stored, minimum) in allowed else 403)
    if response.status_code == 403:
        assert response.json() == {
            "error": {
                "code": "insufficient_ledger_role",
                "message": "Insufficient ledger permission.",
                "details": {},
            }
        }
    app = cast(FastAPI, client.app)
    queries, commits = [], []

    def sql(connection: Connection, cursor: Any, statement: str, *args: Any) -> None:
        if "JOIN ledger_memberships" in statement:
            queries.append(statement)

    def commit(connection: Connection) -> None:
        commits.append(True)

    engine = app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", sql)
    event.listen(engine, "commit", commit)
    try:
        for _ in range(2):
            response = client.get(f"/_test/ledgers/{ledger_id}/mixed", headers=headers)
            assert response.status_code == (200 if stored == "owner" else 403)
        assert len(queries) == len(commits) == 2
    finally:
        event.remove(engine, "before_cursor_execute", sql)
        event.remove(engine, "commit", commit)


def test_client_identity_and_role_fields_have_no_authority(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    client, _, user_id, ledger_id = ledger_client
    foreign = uuid4()
    owned_rows[1].append(foreign)
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(Ledger).values(id=foreign, name="Other", timezone="UTC")
        )
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.user_id == user_id)
            .values(role="viewer")
        )
    claims["user_metadata"] = {
        "sub": "other",
        "user_id": str(uuid4()),
        "ledger_id": str(foreign),
        "role": "owner",
        "full_name": "Ignored",
    }
    token = signing_keys[0].token(claims)
    headers = {
        "Authorization": "Bearer " + token,
        "X-User-ID": str(uuid4()),
        "X-Ledger-ID": str(foreign),
        "X-Role": "owner",
    }
    before = snapshot(provisioning_engine)
    for target, status in [(ledger_id, 200), (foreign, 404)]:
        response = client.request(
            "GET",
            f"/_test/ledgers/{target}/viewer",
            headers=headers,
            params={
                "ledger_id": str(foreign),
                "user_id": str(uuid4()),
                "role": "owner",
            },
            json={"sub": "other", "ledger_id": str(foreign), "role": "owner"},
        )
        assert response.status_code == status
        if status == 200:
            assert response.json() == {
                "user_id": str(user_id),
                "ledger_id": str(ledger_id),
                "role": "viewer",
            }
    assert (
        client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
        == 403
    )
    assert snapshot(provisioning_engine) == before
    parts = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
    payload["sub"] = "other"
    parts[1] = (
        base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    )
    assert (
        client.get(
            f"/_test/ledgers/{ledger_id}/viewer",
            headers={"Authorization": "Bearer " + ".".join(parts)},
        ).status_code
        == 401
    )


def test_unprovisioned_identity_requires_explicit_me(
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    provisioning_settings: ProvisioningSettings,
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    claims["sub"] = owned_rows[0][0]
    headers = {"Authorization": "Bearer " + signing_keys[0].token(claims)}
    with TestClient(
        probe_app(auth_settings, signing_keys, provisioning_settings)
    ) as client:
        before = snapshot(provisioning_engine)
        response = client.get(f"/_test/ledgers/{uuid4()}/owner", headers=headers)
        assert response.status_code == 404 and snapshot(provisioning_engine) == before
        body = client.get("/api/v1/me", headers=headers).json()
        ledger_id = body["ledgers"][0]["id"]
        assert (
            client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
            == 200
        )


def test_service_context_is_required_and_scoped() -> None:
    queries: list[UUID] = []

    def service(
        *, access: LedgerAccess, ledger_id: UUID, query: Callable[[UUID], None]
    ) -> None:
        if not isinstance(access, LedgerAccess) or access.ledger_id != ledger_id:
            raise ValueError("Invalid ledger context")
        require_minimum_role(access=access, minimum_role="editor")
        query(access.ledger_id)

    viewer = LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role="viewer")
    with pytest.raises(TypeError):
        service(ledger_id=viewer.ledger_id, query=queries.append)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        service(
            access=cast(LedgerAccess, None),
            ledger_id=viewer.ledger_id,
            query=queries.append,
        )
    with pytest.raises(ValueError):
        service(access=viewer, ledger_id=uuid4(), query=queries.append)
    with pytest.raises(InsufficientLedgerRole):
        service(access=viewer, ledger_id=viewer.ledger_id, query=queries.append)
    assert queries == []
    editor = viewer.model_copy(update={"role": "editor"})
    service(access=editor, ledger_id=editor.ledger_id, query=queries.append)
    assert queries == [editor.ledger_id]


@pytest.mark.parametrize(
    "failure,status,code,message",
    [
        (LedgerNotFound(), 404, "not_found", "Not found."),
        (
            InsufficientLedgerRole(),
            403,
            "insufficient_ledger_role",
            "Insufficient ledger permission.",
        ),
        (
            LedgerAuthorizationUnavailable(),
            503,
            "authorization_unavailable",
            "Authorization unavailable.",
        ),
        (RuntimeError("exception-sentinel"), 500, "internal_error", "Internal error."),
    ],
)
def test_authorization_error_mapping_and_privacy(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
    status: int,
    code: str,
    message: str,
) -> None:
    client, headers, user_id, ledger_id = ledger_client

    def fail(**kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(ledger_http, "require_ledger_access", fail)
    with caplog.at_level(logging.INFO, logger=ledger_http.__name__):
        response = client.get(
            f"/_test/ledgers/{ledger_id}/viewer",
            headers={**headers, "X-Request-ID": "request-sentinel"},
            params={"secret": "query-sentinel"},
        )
    assert response.status_code == status
    assert response.json() == {
        "error": {"code": code, "message": message, "details": {}}
    }
    assert response.headers["cache-control"] == "no-store"
    assert "www-authenticate" not in response.headers
    assert response.headers.get("retry-after") == ("1" if status == 503 else None)
    for sentinel in [
        headers["Authorization"],
        owned_rows[0][0],
        str(user_id),
        str(ledger_id),
        "metadata-sentinel",
        "name-sentinel",
        "request-sentinel",
        "query-sentinel",
        "exception-sentinel",
    ]:
        assert sentinel not in caplog.text + response.text
    events = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == ledger_http.__name__
    ]
    assert len(events) == 1 and set(events[0]) == {
        "event",
        "outcome",
        "request_id",
        "duration_ms",
    }
    assert events[0]["event"] == "ledger_authorization"
    assert cast(FastAPI, client.app).state.ledger_probe_calls == []


def test_acquisition_and_issuer_fail_closed(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, headers, _, ledger_id = ledger_client

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise OperationalError(None, None, psycopg.OperationalError("url-sentinel"))

    with monkeypatch.context() as patch:
        patch.setattr(Session, "connection", unavailable)
        response = client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers)
    assert (
        response.status_code == 503
        and response.json()["error"]["code"] == "authorization_unavailable"
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            Session,
            "connection",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                TimeoutError("parameter-sentinel")
            ),
        )
        assert (
            client.get(
                f"/_test/ledgers/{ledger_id}/viewer", headers=headers
            ).status_code
            == 503
        )
    cast(FastAPI, client.app).state.trusted_issuer = "issuer-sentinel"
    with monkeypatch.context() as patch:
        patch.setattr(Session, "connection", unavailable)
        response = client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers)
    assert response.status_code == 500 and "issuer-sentinel" not in response.text


def test_logging_failure_never_grants_and_allows_emit_nothing(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, headers, _, ledger_id = ledger_client
    with caplog.at_level(logging.INFO, logger=ledger_http.__name__):
        assert (
            client.get(
                f"/_test/ledgers/{ledger_id}/viewer", headers=headers
            ).status_code
            == 200
        )
    assert not [r for r in caplog.records if r.name == ledger_http.__name__]

    def broken_log(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("log-sentinel")

    monkeypatch.setattr(ledger_http.logger, "warning", broken_log)
    response = client.get(f"/_test/ledgers/{uuid4()}/viewer", headers=headers)
    assert response.status_code == 404 and response.json() == NOT_FOUND


def test_denial_diagnostics_emit_under_default_server_logging() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import time
from uvicorn import Config
from app.auth.ledger import (
    LedgerNotFound, InsufficientLedgerRole, LedgerAuthorizationUnavailable,
)
from app.auth.ledger_http import _error
Config('app.main:app')
for error in (LedgerNotFound(), InsufficientLedgerRole(),
              LedgerAuthorizationUnavailable(), RuntimeError('private-sentinel')):
    _error(error, time.monotonic())
""",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    events = [json.loads(line) for line in result.stderr.splitlines()]
    assert [event["outcome"] for event in events] == [
        "not_found",
        "insufficient_role",
        "unavailable",
        "internal_error",
    ]
    for diagnostic in events:
        assert set(diagnostic) == {"event", "outcome", "request_id", "duration_ms"}
        assert diagnostic["event"] == "ledger_authorization"
        UUID(diagnostic["request_id"])
        assert diagnostic["duration_ms"] >= 0
    assert result.stdout == "" and "private-sentinel" not in result.stderr


def test_cancellation_is_not_internal_error(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, headers, _, ledger_id = ledger_client

    def cancelled(**kwargs: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(ledger_http, "require_ledger_access", cancelled)
    with pytest.raises(BaseException) as caught:
        client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers)
    assert not isinstance(caught.value, ApiError)


@pytest.mark.parametrize(
    "failure,status",
    [
        (psycopg.errors.SerializationFailure("private-sentinel"), 503),
        (psycopg.OperationalError("private-sentinel"), 500),
    ],
)
def test_transaction_end_failure_never_reaches_handler(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    status: int,
) -> None:
    client, headers, _, ledger_id = ledger_client
    app = cast(FastAPI, client.app)

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise failure

    with monkeypatch.context() as patch:
        patch.setattr(app.state.provisioning_engine.dialect, "do_commit", fail)
        response = client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers)
    assert response.status_code == status
    assert "private-sentinel" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert app.state.ledger_probe_calls == []
    assert (
        client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
        == 200
    )


def test_probes_are_absent_from_production_routes_and_openapi(
    auth_settings: AuthSettings, signing_keys: list[SigningKey]
) -> None:
    app = create_app()
    paths = app.openapi()["paths"]
    assert set(paths) == {
        "/api/v1/me",
        "/api/v1/me/mfa",
        "/api/v1/ledgers/{ledger_id}",
        "/api/v1/ledgers/{ledger_id}/members/{user_id}",
        "/health/live",
        "/healthz",
        "/api/v1/ledgers/{ledger_id}/category-preferences",
        "/api/v1/ledgers/{ledger_id}/category-preferences/{preference_id}",
        "/api/v1/ledgers/{ledger_id}/merchant-item-mappings",
        "/api/v1/ledgers/{ledger_id}/merchant-item-mappings/{mapping_id}",
        "/api/v1/ledgers/{ledger_id}/merchants",
        "/api/v1/ledgers/{ledger_id}/merchants/{merchant_id}/category-profile",
        "/api/v1/ledgers/{ledger_id}/categories",
        "/api/v1/ledgers/{ledger_id}/categories/{category_id}",
        "/api/v1/ledgers/{ledger_id}/payment-methods",
        "/api/v1/ledgers/{ledger_id}/payment-methods/{payment_method_id}",
        "/api/v1/ledgers/{ledger_id}/reimbursements",
        "/api/v1/ledgers/{ledger_id}/reimbursements/{group_id}",
        "/api/v1/ledgers/{ledger_id}/reimbursements/{group_id}/status",
        (
            "/api/v1/ledgers/{ledger_id}/reimbursements/"
            "{group_id}/expenses/{transaction_id}"
        ),
        (
            "/api/v1/ledgers/{ledger_id}/reimbursements/"
            "{group_id}/payments/{transaction_id}"
        ),
        "/api/v1/ledgers/{ledger_id}/transactions",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/void",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/items/{item_id}",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/relations",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/suggestions",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/suggestions/dismiss",
        (
            "/api/v1/ledgers/{ledger_id}/transactions/"
            "{transaction_id}/relations/{relation_id}"
        ),
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/evidence",
        "/api/v1/ledgers/{ledger_id}/transactions/{transaction_id}/evidence/{bundle_id}",
        "/api/v1/ledgers/{ledger_id}/evidence/review-count",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/counts",
        "/api/v1/ledgers/{ledger_id}/exports/transactions",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/items",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/order",
        "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/process",
        "/api/v1/ledgers/{ledger_id}/evidence/files/{file_id}/download",
        "/api/v1/ledgers/{ledger_id}/proposals",
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}",
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept",
        "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/reject",
        "/api/v1/ledgers/{ledger_id}/reports/monthly",
        "/api/v1/ledgers/{ledger_id}/reports/cash-flow",
        "/api/v1/ledgers/{ledger_id}/reports/glance",
        "/api/v1/ledgers/{ledger_id}/reports/personal-spending",
        "/api/v1/ledgers/{ledger_id}/reports/merchants",
        "/api/v1/ledgers/{ledger_id}/monthly-targets",
        "/api/v1/ledgers/{ledger_id}/monthly-targets/{target_id}",
    }
    assert set(paths["/api/v1/ledgers/{ledger_id}/categories"]) == {"get", "post"}
    assert set(paths["/api/v1/ledgers/{ledger_id}/monthly-targets"]) == {"get", "post"}
    assert set(paths["/api/v1/ledgers/{ledger_id}/monthly-targets/{target_id}"]) == {
        "patch",
        "delete",
    }
    assert set(paths["/api/v1/ledgers/{ledger_id}/payment-methods"]) == {"get", "post"}
    assert set(
        paths["/api/v1/ledgers/{ledger_id}/payment-methods/{payment_method_id}"]
    ) == {"patch", "delete"}
    assert set(paths["/api/v1/ledgers/{ledger_id}/categories/{category_id}"]) == {
        "patch",
        "delete",
    }
    assert not any("_test" in getattr(route, "path", "") for route in app.routes)
    probe = probe_app(auth_settings, signing_keys)
    assert probe.openapi()["paths"]["/_test/ledgers/{ledger_id}/owner"]["get"][
        "security"
    ]
    with pytest.raises(ValueError) as error:
        require_ledger_role(cast(Role, "role-sentinel"))
    assert "role-sentinel" not in str(error.value)


def test_every_ledger_route_hides_a_foreign_ledger(
    ledger_client: tuple[TestClient, dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    """An authenticated user who is not a member gets the private 404 on every route."""
    client, headers, _, _ = ledger_client
    foreign = uuid4()
    owned_rows[1].append(foreign)
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(Ledger).values(id=foreign, name="Private", timezone="UTC")
        )
    paths = cast(FastAPI, client.app).openapi()["paths"]
    requests = [
        (method, path)
        for path, operations in paths.items()
        if path.startswith("/api/v1/ledgers/{ledger_id}")
        for method in operations
    ]
    assert len(requests) > 50
    exposed = []
    for method, path in requests:
        url = path.replace("{ledger_id}", str(foreign))
        while "{" in url:
            start = url.index("{")
            url = url[:start] + str(uuid4()) + url[url.index("}") + 1 :]
        response = client.request(method.upper(), url, headers=headers)
        if response.status_code != 404 or response.json() != NOT_FOUND:
            exposed.append(f"{method.upper()} {path} -> {response.status_code}")
    assert exposed == []
