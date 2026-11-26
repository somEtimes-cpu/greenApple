import asyncio
import importlib
import importlib.util
import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType
from typing import Any
from uuid import UUID

import httpx
import psycopg
import pytest
from conftest import SigningKey
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from payment_method_support import (
    ensure,
    methods,
    owned_post,
    private_failures,
    snapshot,
    unchanged,
)
from pydantic import SecretStr
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import DBAPIError
from starlette.requests import ClientDisconnect
from tenant_support import TenantScenario
from test_category_http import HTTPSetup, direct_request, headers
from test_category_http import category_http_setup as _setup
from test_payment_method_schema_postgres import owned_database

from app.auth.settings import AuthSettings
from app.http import responses as http_responses
from app.http import session as http_session
from app.http.errors import ApiError
from app.main import create_app
from app.models import PaymentMethod
from app.payment_methods.contracts import (
    PaymentMethodListResponse,
    PaymentMethodResponse,
)
from app.provisioning.settings import ProvisioningSettings

category_http_setup = _setup


@pytest.fixture
def ambiguity_setup(
    postgres_engine: Engine,
    auth_settings: AuthSettings,
    signing_keys: list[SigningKey],
    token_for: Callable[..., str],
) -> Iterator[HTTPSetup]:
    # Own this database. Ambiguous candidates stay intact, independently verified,
    # until this fixture removes exactly the database it actually created.
    with owned_database(postgres_engine) as engine:
        from conftest import migration_config

        from alembic import command

        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        app = create_app(
            auth_settings=auth_settings,
            provisioning_settings=ProvisioningSettings(
                database_url=SecretStr(
                    engine.url.render_as_string(hide_password=False)
                ),
                default_ledger_timezone="UTC",
            ),
            auth_transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"keys": [signing_keys[0].jwk()]})
            ),
        )
        try:
            with TestClient(app) as client:
                yield scenario, scenario.commit_pair(), client, token_for
        finally:
            scenario._close()


def payment_path(ledger: UUID, key: UUID | str | None = None) -> str:
    return f"/api/v1/ledgers/{ledger}/payment-methods" + (
        f"/{key}" if key is not None else ""
    )


def require_http() -> ModuleType:
    assert importlib.util.find_spec("app.payment_methods.http") is not None, (
        "Payment routes must exist"
    )
    return importlib.import_module("app.payment_methods.http")


@private_failures
def test_empty_list_does_not_initialize_cash(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token_for = category_http_setup
    before = snapshot(scenario.engine)
    response = client.get(
        payment_path(pair.a.ledger_id), headers=headers(token_for, pair.a.subject)
    )
    ensure(response.status_code == 200 and response.json() == {"payment_methods": []})
    ensure(response.headers["cache-control"] == "no-store")
    unchanged(scenario.engine, before)


@pytest.mark.parametrize(
    "extra",
    [
        "pan",
        "cvv",
        "cvc",
        "card_number",
        "metadata",
        "ledger_id",
        "user_id",
        "role",
        "active",
        "is_system",
    ],
)
@private_failures
def test_forbidden_fields_rejected_without_writes(
    category_http_setup: HTTPSetup, extra: str
) -> None:
    scenario, pair, client, token_for = category_http_setup
    before = snapshot(scenario.engine)
    response = client.post(
        payment_path(pair.a.ledger_id),
        headers=headers(token_for, pair.a.subject),
        json={"type": "card", "last_four": "0012", extra: None},
    )
    ensure(
        response.status_code == 422
        and response.json()
        == {
            "error": {
                "code": "validation_error",
                "message": "Invalid payment method request.",
                "details": {},
            }
        }
    )
    ensure(response.headers["cache-control"] == "no-store")
    unchanged(scenario.engine, before)


@pytest.mark.parametrize("method", ["get", "post", "patch", "delete"])
@private_failures
def test_authority_precedes_hostile_resource_input(
    category_http_setup: HTTPSetup, method: str
) -> None:
    _, pair, client, token_for = category_http_setup
    key = "not-a-method" if method in {"patch", "delete"} else None
    path = payment_path(pair.b.ledger_id, key) + "?status=invalid&status=all"
    for auth, status in [
        ({}, 401),
        ({"Authorization": "Bearer invalid"}, 401),
        (headers(token_for, pair.a.subject), 404),
    ]:
        response = client.request(method, path, headers=auth, content=b"x" * 4097)
        ensure(response.status_code == status)


@pytest.mark.parametrize(
    "query", ["status=", "status=invalid", "status=all&status=active", "user_id=x"]
)
@private_failures
def test_query_validation_after_membership(
    category_http_setup: HTTPSetup, query: str
) -> None:
    _, pair, client, token_for = category_http_setup
    response = client.get(
        payment_path(pair.a.ledger_id) + "?" + query,
        headers=headers(token_for, pair.a.subject),
    )
    ensure(response.status_code == 422)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type":"cash","type":"card"}',
        b'{"type":"cash","nickname":NaN}',
        b"{",
        b"[]",
        b'{"type":"card","last_four":"1234567890123456"}',
    ],
)
@private_failures
def test_unsafe_json_is_fixed_validation_failure(
    category_http_setup: HTTPSetup, raw: bytes
) -> None:
    _, pair, client, token_for = category_http_setup
    response = client.post(
        payment_path(pair.a.ledger_id),
        headers={
            **headers(token_for, pair.a.subject),
            "Content-Type": "application/json",
        },
        content=raw,
    )
    ensure(response.status_code == 422 and "1234567890123456" not in response.text)


def test_payment_helper_requires_creation_witness() -> None:
    support = importlib.import_module("payment_method_support")
    assert hasattr(support, "owned_post"), (
        "Payment creation support requires correlated INSERT evidence"
    )


@private_failures
def test_real_lifecycle_and_public_contract(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token_for = category_http_setup
    auth = headers(token_for, pair.a.subject)
    with methods(scenario) as owned:
        with owned_post(
            owned,
            client,
            pair.a.ledger_id,
            auth,
            data={
                "type": "card",
                "last_four": "0012",
                "network": "Visa",
                "nickname": "  Label  ",
            },
        ) as response:
            ensure(response.status_code == 201)
            body = response.json()
            ensure(
                set(body)
                == {
                    "id",
                    "type",
                    "network",
                    "nickname",
                    "last_four",
                    "institution",
                    "active",
                    "created_at",
                    "updated_at",
                }
            )
            ensure(body["nickname"] == "Label" and body["institution"] is None)
            key = UUID(body["id"])
        changed = client.patch(
            payment_path(pair.a.ledger_id, key),
            headers=auth,
            json={"nickname": None, "active": False},
        )
        ensure(changed.status_code == 200 and changed.json()["nickname"] is None)
        ensure(
            client.get(payment_path(pair.a.ledger_id), headers=auth).json()
            == {"payment_methods": []}
        )
        for _ in range(2):
            deleted = client.delete(payment_path(pair.a.ledger_id, key), headers=auth)
            ensure(
                deleted.status_code == 204
                and deleted.content == b""
                and deleted.headers["cache-control"] == "no-store"
            )
        restored = client.patch(
            payment_path(pair.a.ledger_id, key), headers=auth, json={"active": True}
        )
        ensure(restored.status_code == 200 and restored.json()["active"])


@pytest.mark.parametrize(
    "size,declared",
    [(4096, None), (4097, None), (4097, "1"), (4096, "9" * 5000)],
    ids=["limit", "overflow", "understated", "huge"],
)
def test_stream_cap_before_append_and_no_overflow_drain(
    size: int, declared: str | None
) -> None:
    module = require_http()
    consumed: list[int] = []
    chunks = [b"x" * 2000, b"x" * (size - 2000), b"sentinel"]

    async def receive() -> dict[str, Any]:
        index = len(consumed)
        consumed.append(index)
        return {"type": "http.request", "body": chunks[index], "more_body": index < 1}

    entries = [(b"content-type", b"application/json")]
    if declared is not None:
        entries.append((b"content-length", declared.encode()))
    request = Request({"type": "http", "headers": entries}, receive)
    if size == 4096 and declared is None:
        assert len(asyncio.run(module._read_body(request))) == 4096
    else:
        with pytest.raises(ApiError) as caught:
            asyncio.run(module._read_body(request))
        assert caught.value.status_code == 413
    assert len(consumed) == (0 if declared and len(declared) > 4 else 2)


@pytest.mark.parametrize("failure", ["cancel", "disconnect"])
def test_stream_cancellation_and_disconnect_propagate(failure: str) -> None:
    module = require_http()

    async def receive() -> Any:
        if failure == "cancel":
            raise asyncio.CancelledError
        return {"type": "http.disconnect"}

    request = Request(
        {"type": "http", "headers": [(b"content-type", b"application/json")]}, receive
    )
    with pytest.raises(
        asyncio.CancelledError if failure == "cancel" else ClientDisconnect
    ):
        asyncio.run(module._read_body(request))


@private_failures
def test_openapi_is_explicit_without_early_body_validation(
    category_http_setup: HTTPSetup,
) -> None:
    _, _, client, _ = category_http_setup
    spec = client.get("/openapi.json").json()
    collection = spec["paths"]["/api/v1/ledgers/{ledger_id}/payment-methods"]
    item = spec["paths"][
        "/api/v1/ledgers/{ledger_id}/payment-methods/{payment_method_id}"
    ]
    ensure(set(collection) == {"get", "post"} and set(item) == {"patch", "delete"})
    schema = collection["post"]["requestBody"]["content"]["application/json"]["schema"]
    ensure(
        len(schema["oneOf"]) == 2
        and all(branch["additionalProperties"] is False for branch in schema["oneOf"])
    )
    ensure(
        {
            p["name"]
            for p in item["patch"]["parameters"]
            if p["in"] == "path" and p["required"]
        }
        == {"ledger_id", "payment_method_id"}
    )


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
@pytest.mark.parametrize("failure", ["none", "before", "after"])
@private_failures
def test_http_success_waits_for_confirmed_commit(
    ambiguity_setup: HTTPSetup,
    method: str,
    failure: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.payment_methods.http as boundary

    scenario, pair, client, token_for = ambiguity_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="card", last_four="0012", nickname="Before"
        )
        entered, release, prepared = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        local = threading.local()
        real_commit, real_response = (
            engine.dialect.do_commit,
            getattr(boundary, "Response"),
        )
        successes: list[int] = []
        starts: list[int] = []
        original_app = client.app

        async def observed_app(scope: Any, receive: Any, send: Any) -> None:
            async def observed_send(message: Any) -> None:
                if message["type"] == "http.response.start":
                    starts.append(message["status"])
                await send(message)

            await original_app(scope, receive, observed_send)

        def mark(
            connection: Any,
            cursor: Any,
            statement: Any,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            compiled = context.compiled
            if compiled is None:
                return
            clause = compiled.statement
            tables = (
                clause.get_final_froms()
                if getattr(clause, "is_select", False)
                else [getattr(clause, "table", None)]
            )
            if any(
                getattr(table, "name", None) == "payment_methods" for table in tables
            ):
                local.payment = True
                if method == "DELETE":
                    prepared.set()

        def commit(connection: Any) -> None:
            if not getattr(local, "payment", False):
                real_commit(connection)
                return
            local.payment = False
            ensure(prepared.is_set())
            entered.set()
            ensure(release.wait(5))
            if failure == "before":
                raise RuntimeError("private commit failure")
            real_commit(connection)
            if failure == "after":
                raise DBAPIError(
                    None,
                    None,
                    psycopg.OperationalError("private commit failure"),
                    connection_invalidated=True,
                )

        def constructor(*args: Any, **kwargs: Any) -> Any:
            successes.append(kwargs.get("status_code", 200))
            ensure(release.is_set())
            return real_response(*args, **kwargs)

        data = (
            {"type": "card", "last_four": "0012"}
            if method == "POST"
            else {"nickname": "After"}
        )
        payload = json.dumps(data).encode() if method in {"POST", "PATCH"} else b""
        target = payment_path(
            pair.a.ledger_id, key if method in {"PATCH", "DELETE"} else None
        )
        event.listen(engine, "after_cursor_execute", mark)
        try:
            with (
                monkeypatch.context() as patch,
                ThreadPoolExecutor(max_workers=1) as workers,
            ):
                for model in (PaymentMethodResponse, PaymentMethodListResponse):
                    hook_method = (
                        "model_validate"
                        if model is PaymentMethodResponse
                        else "__init__"
                    )
                    real = getattr(model, hook_method)

                    def materialize(
                        *args: Any, _real: Any = real, **kwargs: Any
                    ) -> Any:
                        result = _real(*args, **kwargs)
                        prepared.set()
                        return result

                    patch.setattr(model, hook_method, materialize)
                patch.setattr(engine.dialect, "do_commit", commit)
                patch.setattr(boundary, "Response", constructor)
                patch.setattr(http_responses, "Response", constructor)
                patch.setattr(client, "app", observed_app)
                future = workers.submit(
                    direct_request,
                    client,
                    target=target,
                    auth=headers(token_for, pair.a.subject),
                    chunks=[payload],
                    method=method,
                )
                try:
                    ensure(
                        entered.wait(5)
                        and not future.done()
                        and not successes
                        and not starts
                    )
                finally:
                    release.set()
                status, body, _ = future.result(timeout=5)
            expected = (
                (201 if method == "POST" else 204 if method == "DELETE" else 200)
                if failure == "none"
                else 500
                if failure == "before"
                else 503
            )
            ensure(status == expected)
            ensure(starts == [expected])
            ensure(bool(successes) == (failure == "none"))
            if failure != "none":
                ensure(b"private commit failure" not in body and b"0012" not in body)
            with scenario.engine.connect() as observer:
                rows = list(
                    observer.execute(
                        select(
                            PaymentMethod.id,
                            PaymentMethod.nickname,
                            PaymentMethod.active,
                        ).where(PaymentMethod.ledger_id == pair.a.ledger_id)
                    )
                )
            if method == "POST":
                ensure(len(rows) == (1 if failure == "before" else 2))
            elif method == "PATCH":
                ensure(
                    rows[0].nickname == ("Before" if failure == "before" else "After")
                )
            elif method == "DELETE":
                ensure(rows[0].active == (failure == "before"))
        finally:
            event.remove(engine, "after_cursor_execute", mark)


@pytest.mark.parametrize(
    "size,chunks,declared",
    [
        (4096, "one", None),
        (4097, "one", None),
        (4097, "many", None),
        (4097, "one", "1"),
        (4096, "one", "9" * 5000),
    ],
    ids=["boundary", "overflow", "chunked", "understated", "huge"],
)
@private_failures
def test_received_utf8_byte_limit_on_real_authorized_route(
    ambiguity_setup: HTTPSetup, size: int, chunks: str, declared: str | None
) -> None:
    _, pair, client, token_for = ambiguity_setup
    raw = json.dumps(
        {"type": "card", "last_four": "0012", "nickname": "é"}, ensure_ascii=False
    ).encode()
    raw += b" " * (size - len(raw))
    parts = (
        [raw] if chunks == "one" else [raw[i : i + 64] for i in range(0, len(raw), 64)]
    )
    expected = 201 if size == 4096 and declared is None else 413
    if expected == 413:
        parts.append(b"sentinel")
    status, _, consumed = direct_request(
        client,
        target=payment_path(pair.a.ledger_id),
        auth=headers(token_for, pair.a.subject),
        chunks=parts,
        extra_headers={"Content-Length": declared} if declared else None,
        forbidden_after=len(parts) - 1 if expected == 413 else None,
    )
    ensure(status == expected and consumed <= len(parts) - (expected == 413))


@private_failures
def test_denied_body_and_nonempty_delete_never_drain(
    category_http_setup: HTTPSetup,
) -> None:
    _, pair, client, token_for = category_http_setup
    status, _, consumed = direct_request(
        client,
        target=payment_path(pair.a.ledger_id),
        auth={},
        chunks=[b"x" * 5000],
        forbidden_after=0,
    )
    ensure(status == 401 and consumed == 0)
    status, _, consumed = direct_request(
        client,
        target=payment_path(pair.a.ledger_id, "00112233-4455-6677-8899-aabbccddeeff"),
        auth=headers(token_for, pair.a.subject),
        chunks=[b"", b"private", b"sentinel"],
        method="DELETE",
        forbidden_after=2,
    )
    ensure(status == 422 and consumed == 2)


@private_failures
def test_locked_descriptor_overflow_preserves_all_state(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = category_http_setup
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id,
            type="card",
            last_four="0012",
            nickname="1" * 6,
            network="2" * 5,
        )
        before = snapshot(scenario.engine)
        response = client.patch(
            payment_path(pair.a.ledger_id, key),
            headers=headers(token_for, pair.a.subject),
            json={"institution": "3", "active": False},
        )
        ensure(
            response.status_code == 422
            and response.headers["cache-control"] == "no-store"
        )
        unchanged(scenario.engine, before)


@private_failures
def test_invalid_digits_are_rejected_before_payment_sql(
    category_http_setup: HTTPSetup,
) -> None:
    from fastapi import FastAPI

    scenario, pair, client, token_for = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    queries: list[bool] = []

    def observe(connection: Any, statement: Any, *args: Any) -> None:
        if (
            getattr(getattr(statement, "table", None), "name", None)
            == "payment_methods"
        ):
            queries.append(True)

    event.listen(engine, "before_execute", observe)
    try:
        response = client.post(
            payment_path(pair.a.ledger_id),
            headers=headers(token_for, pair.a.subject),
            json={"type": "card", "last_four": "9" * 16},
        )
        ensure(response.status_code == 422 and not queries)
    finally:
        event.remove(engine, "before_execute", observe)


@private_failures
def test_auth_transport_and_selector_checkout_precedence(
    category_http_setup: HTTPSetup,
) -> None:
    _, pair, client, token_for = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    checkouts: list[bool] = []

    def checkout(*args: Any) -> None:
        checkouts.append(True)

    event.listen(engine, "checkout", checkout)
    try:
        malformed = client.post(
            payment_path(pair.a.ledger_id),
            headers={"Authorization": "Bearer"},
            content=b"x" * 4097,
        )
        ensure(
            malformed.status_code == 400
            and "www-authenticate" in malformed.headers
            and not checkouts
        )
        auth = headers(token_for, pair.a.subject)
        private = client.get("/api/v1/ledgers/not-ledger/payment-methods", headers=auth)
        ensure(private.status_code == 404 and not checkouts)
        malformed_child = client.patch(
            payment_path(pair.a.ledger_id, "not-method"), headers=auth, json={}
        )
        ensure(malformed_child.status_code == 404 and len(checkouts) == 1)
        checkouts.clear()
        invalid = client.post(
            payment_path(pair.a.ledger_id),
            headers=auth,
            json={"type": "card", "last_four": "9" * 16},
        )
        ensure(invalid.status_code == 422 and len(checkouts) == 1)
    finally:
        event.remove(engine, "checkout", checkout)


def test_worker_wait_cancellation_is_not_mapped_to_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = require_http()

    async def cancelled(*args: Any, **kwargs: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(http_session, "run_in_threadpool", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(module._run(Request({"type": "http"}), lambda _: None))
