import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from importlib import import_module, util
from threading import Event
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import migration_config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from payment_method_support import Methods
from pydantic import SecretStr
from sqlalchemy import Engine, event
from starlette.requests import ClientDisconnect, Request
from tenant_support import TenantScenario, auth_headers
from test_payment_method_schema_postgres import owned_database
from test_transaction_api_writes_postgres import data, services
from transaction_api_support import (
    AggregateSetup,
    CreationWitness,
    snapshot_aggregate_database,
)
from transaction_support import ensure, private_transaction_failures

from alembic import command
from app.http import responses as http_responses
from app.http import session as http_session
from app.http.errors import ApiError
from app.provisioning.settings import ProvisioningSettings

pytest_plugins = ["transaction_support", "transaction_api_support"]


def boundary() -> Any:
    ensure(util.find_spec("app.transactions.http") is not None)
    return import_module("app.transactions.http")


def resource_engine(setup: AggregateSetup) -> Engine:
    return cast(Engine, cast(FastAPI, setup.client.app).state.provisioning_engine)


def path(
    setup: AggregateSetup,
    key: UUID | str | None = None,
    *,
    actor: str = "a",
    ledger_id: UUID | str | None = None,
    void: bool = False,
) -> str:
    ledger = ledger_id or (setup.pair.a if actor == "a" else setup.pair.b).ledger_id
    return (
        f"/api/v1/ledgers/{ledger}/transactions"
        + (f"/{key}" if key is not None else "")
        + ("/void" if void else "")
    )


def call(
    setup: AggregateSetup,
    method: str = "GET",
    *,
    key: UUID | str | None = None,
    actor: str = "a",
    ledger_id: UUID | None = None,
    void: bool = False,
    witnesses: list[CreationWitness] | None = None,
    **kwargs: Any,
) -> Any:
    boundary()
    tenant = setup.pair.a if actor == "a" else setup.pair.b
    headers = kwargs.pop(
        "headers", auth_headers(setup.token_for(subject=tenant.subject))
    )
    support = import_module("transaction_api_support")
    with support.observe_mutation(resource_engine(setup)) as witness:
        witness.expect_identity(
            ledger_id=ledger_id or tenant.ledger_id,
            user_id=tenant.user_id,
            transaction_id=key if isinstance(key, UUID) else None,
            event_type="transaction.voided"
            if void
            else ("transaction.updated" if key is not None else "transaction.created"),
        )
        try:
            response = setup.client.request(
                method,
                path(setup, key, actor=actor, ledger_id=ledger_id, void=void),
                headers=headers,
                **kwargs,
            )
        finally:
            if witnesses is None:
                setup.ownership.reconcile(witness)
            else:
                witnesses.append(witness)
    if response.status_code == 201:
        valid = False
        try:
            payload = response.json()
            valid = (
                witness.target is not None
                and isinstance(payload, dict)
                and payload.get("id") == str(witness.target)
                and response.headers.get("Location")
                == (
                    f"/api/v1/ledgers/{witness.ledger_id}/transactions/{witness.target}"
                )
            )
        except (ValueError, TypeError):
            pass
        # Receipt assertions follow confirmed-witness reconciliation, never
        # create ownership. Their failure cannot redirect or lose exact cleanup.
        ensure(valid)
    return response


def create(setup: AggregateSetup, **changes: Any) -> UUID:
    response = call(setup, "POST", json=data(setup, **changes).model_dump(mode="json"))
    ensure(response.status_code == 201)
    return UUID(response.json()["id"])


@private_transaction_failures
def test_five_operations_success_shape_location_and_no_store(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    response = call(setup, "POST", json=data(setup).model_dump(mode="json"))
    ensure(
        response.status_code == 201 and response.headers["Cache-Control"] == "no-store"
    )
    key = UUID(response.json()["id"])
    ensure(response.headers["Location"] == path(setup, key))
    responses = [
        call(setup),
        call(setup, key=key),
        call(setup, "PATCH", key=key, json={"notes": "Private HTTP edit"}),
        call(setup, "POST", key=key, void=True),
    ]
    ensure(
        all(
            item.status_code == 200
            and item.headers["Cache-Control"] == "no-store"
            and "Location" not in item.headers
            for item in responses
        )
    )
    ensure(responses[-1].json()["status"] == "voided")


@pytest.mark.parametrize("operation", ["list", "create", "detail", "patch", "void"])
@private_transaction_failures
def test_transaction_auth_before_validation(
    transaction_api_setup: AggregateSetup, operation: str
) -> None:
    setup = transaction_api_setup
    boundary()
    method = (
        "PATCH"
        if operation == "patch"
        else "POST"
        if operation in {"create", "void"}
        else "GET"
    )
    key = "not-a-uuid" if operation in {"detail", "patch", "void"} else None
    shared = setup.pair.shared_ledger_id
    ensure(shared is not None)
    before = snapshot_aggregate_database(setup.engine)
    checkouts = [0]

    def checkout(*args: Any) -> None:
        checkouts[0] += 1

    event.listen(resource_engine(setup), "checkout", checkout)
    try:
        for ledger, headers, expected in (
            (setup.pair.a.ledger_id, {}, 401),
            (
                "invalid-ledger",
                auth_headers(setup.token_for(subject=setup.pair.a.subject)),
                404,
            ),
            (
                setup.pair.a.ledger_id,
                auth_headers(setup.token_for(subject="Private unknown HTTP subject")),
                404,
            ),
        ):
            previous = checkouts[0]
            response = setup.client.request(
                method,
                path(setup, key, ledger_id=ledger, void=operation == "void")
                + "?unexpected=yes",
                headers=headers,
                content=b"not JSON",
            )
            ensure(
                response.status_code == expected
                and response.headers["Cache-Control"] == "no-store"
            )
            if ledger == "invalid-ledger" or expected == 401:
                ensure(checkouts[0] == previous)
            ensure(("WWW-Authenticate" in response.headers) == (expected == 401))
        if operation in {"create", "patch", "void"}:
            response = setup.client.request(
                method,
                path(setup, key, ledger_id=shared, void=operation == "void")
                + "?unexpected=yes",
                headers=auth_headers(setup.token_for(subject=setup.pair.b.subject)),
                content=b"not JSON",
            )
            ensure(
                response.status_code == 403
                and "WWW-Authenticate" not in response.headers
            )
        previous = checkouts[0]
        response = setup.client.request(
            method,
            path(setup, key, void=operation == "void") + "?unexpected=yes",
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
            content=b"not JSON",
        )
        ensure(
            response.status_code == (404 if key else 422)
            and checkouts[0] == previous + 1
        )
    finally:
        event.remove(resource_engine(setup), "checkout", checkout)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case",
    [
        "numeric",
        "huge_numeric",
        "exponent",
        "nan",
        "boolean",
        "array",
        "null",
        "invalid_utf8",
        "duplicate",
        "nested_duplicate",
        "unknown",
        "unknown_child",
        "deep",
        "bad_uuid",
        "bad_date",
        "bad_currency",
        "bad_amount",
    ],
)
@private_transaction_failures
def test_transaction_json_rejects_original_invalid_values(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    boundary()
    values = data(setup).model_dump(mode="json")
    raw = json.dumps(values).encode()
    replacements = {
        "numeric": b"12",
        "huge_numeric": b"9" * 10000,
        "exponent": b"1e1",
        "nan": b"NaN",
        "boolean": b"true",
    }
    if case in replacements:
        raw = raw.replace(b'"12.0000"', replacements[case], 1)
    elif case in {"array", "null", "invalid_utf8", "deep"}:
        raw = {
            "array": b"[]",
            "null": b"null",
            "invalid_utf8": b"\xff",
            "deep": b'{"notes":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"}",
        }[case]
    elif case == "duplicate":
        raw = b'{"notes":"first","notes":"second"}'
    elif case == "nested_duplicate":
        raw = b'{"allocations":[{"amount":"1","amount":"2"}]}'
    else:
        if case == "unknown":
            values["created_by_user_id"] = str(setup.pair.b.user_id)
        elif case == "unknown_child":
            values["allocations"][0]["source"] = "model"
        else:
            field = {
                "bad_uuid": "payment_method_id",
                "bad_date": "occurred_on",
                "bad_currency": "currency",
                "bad_amount": "amount",
            }[case]
            values[field] = {
                "bad_uuid": uuid4().hex,
                "bad_date": "2026-1-2",
                "bad_currency": "ZZZ",
                "bad_amount": "1.00001",
            }[case]
        raw = json.dumps(values).encode()
    before = snapshot_aggregate_database(setup.engine)
    response = call(
        setup,
        "POST",
        content=raw,
        headers={
            **auth_headers(setup.token_for(subject=setup.pair.a.subject)),
            "Content-Type": "application/json",
        },
    )
    ensure(
        response.status_code == 422
        and response.json()
        == {
            "error": {
                "code": "validation_error",
                "message": "Invalid transaction request.",
                "details": {},
            }
        }
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "duplicate",
        "unicode_limit",
        "leading_zero",
        "zero_limit",
        "large_limit",
        "reverse_dates",
        "bad_filter_uuid",
        "too_long",
        "bad_cursor",
        "cursor_other_ledger",
    ],
)
@private_transaction_failures
def test_raw_query_is_bounded_strict_and_scoped(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    boundary()
    queries = {
        "unknown": "page=1",
        "duplicate": "status=all&status=all",
        "unicode_limit": "limit=١",
        "leading_zero": "limit=01",
        "zero_limit": "limit=0",
        "large_limit": "limit=101",
        "reverse_dates": "date_from=2026-02-01&date_to=2026-01-01",
        "bad_filter_uuid": "category_id=" + uuid4().hex,
        "too_long": "cursor=" + "x" * 4096,
        "bad_cursor": "cursor=!!",
    }
    if case == "cursor_other_ledger":
        from datetime import date

        from app.transactions.contracts import TransactionListQuery
        from app.transactions.cursor import encode_cursor

        token = encode_cursor(
            access=setup.access("b"),
            query=TransactionListQuery(),
            occurred_on=date(2026, 1, 2),
            transaction_id=uuid4(),
        )
        query = "cursor=" + token
    else:
        query = queries[case]
    before = snapshot_aggregate_database(setup.engine)
    response = setup.client.get(
        path(setup) + "?" + query,
        headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
    )
    ensure(response.status_code == 422 and response.json()["error"]["details"] == {})
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("case", ["unhyphenated", "braces", "urn", "text"])
@private_transaction_failures
def test_item_uuid_is_private_and_strict(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    key = create(setup)
    candidate = {
        "unhyphenated": key.hex,
        "braces": "{" + str(key) + "}",
        "urn": key.urn,
        "text": "invalid",
    }[case]
    response = call(setup, key=candidate)
    ensure(
        response.status_code == 404
        and response.json()
        == {"error": {"code": "not_found", "message": "Not found.", "details": {}}}
    )
    ensure(call(setup, key=str(key).upper()).status_code == 200)


@pytest.mark.parametrize(
    "case",
    [
        "charset",
        "compression",
        "media",
        "duplicate_media",
        "duplicate_encoding",
        "duplicate_length",
        "negative_length",
        "huge_length_text",
        "huge_declared",
        "oversized_actual",
        "exact",
        "whitespace",
    ],
)
@private_transaction_failures
def test_transaction_body_transport_contract(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    boundary()
    headers = list(
        auth_headers(setup.token_for(subject=setup.pair.a.subject)).items()
    ) + [("Content-Type", "application/json; charset=utf-8")]
    raw = json.dumps(data(setup).model_dump(mode="json")).encode()
    status = 415
    if case == "charset":
        headers[-1] = ("Content-Type", "application/json;charset=latin-1")
    elif case == "compression":
        headers.append(("Content-Encoding", "gzip"))
    elif case == "media":
        headers[-1] = ("Content-Type", "text/plain")
    elif case == "duplicate_media":
        headers.append(("Content-Type", "application/json"))
    elif case == "duplicate_encoding":
        headers.extend(
            [("Content-Encoding", "identity"), ("Content-Encoding", "identity")]
        )
    elif case == "duplicate_length":
        headers.extend(
            [("Content-Length", str(len(raw))), ("Content-Length", str(len(raw)))]
        )
        status = 422
    elif case in {"negative_length", "huge_length_text"}:
        headers.append(
            ("Content-Length", "-1" if case == "negative_length" else "9" * 10000)
        )
        status = 422
    elif case == "huge_declared":
        headers.append(("Content-Length", "65537"))
        status = 413
    elif case == "oversized_actual":
        raw += b" " * (65537 - len(raw))
        headers.append(("Content-Length", "1"))
        status = 413
    else:
        raw = (
            (b" " * (65536 - len(raw)) + raw)
            if case == "exact"
            else b"\n\t " + raw + b" \n"
        )
        status = 201
    response = call(setup, "POST", content=raw, headers=headers)
    ensure(
        response.status_code == status
        and response.headers["Cache-Control"] == "no-store"
    )


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "understated",
        "oversized_chunk",
        "disconnect",
        "cancel",
        "void",
        "declared_oversized",
    ],
)
@private_transaction_failures
def test_streaming_count_early_stop_and_cancellation(case: str) -> None:
    http = boundary()
    receives = [0]

    async def receive() -> dict[str, Any]:
        receives[0] += 1
        if case == "disconnect":
            return {"type": "http.disconnect"}
        if case == "cancel":
            raise asyncio.CancelledError()
        if case == "void":
            return {"type": "http.request", "body": b"x", "more_body": True}
        return {
            "type": "http.request",
            "body": b"x" * (65537 if case == "oversized_chunk" else 40000),
            "more_body": True,
        }

    headers = [(b"content-type", b"application/json")]
    if case in {"understated", "declared_oversized"}:
        headers.append((b"content-length", b"1" if case == "understated" else b"65537"))
    request = Request(
        {"type": "http", "method": "POST", "path": "/", "headers": headers}, receive
    )
    expected = (
        ClientDisconnect
        if case == "disconnect"
        else asyncio.CancelledError
        if case == "cancel"
        else ApiError
    )
    with pytest.raises(expected) as caught:
        asyncio.run(
            http.read_empty_body(request, invalid=http.INVALID_TRANSACTION)
            if case == "void"
            else http.read_transaction_body(request)
        )
    if case not in {"disconnect", "cancel"}:
        ensure(
            cast(ApiError, caught.value).status_code == (422 if case == "void" else 413)
        )
    ensure(
        receives[0]
        == (
            0
            if case == "declared_oversized"
            else 1
            if case in {"oversized_chunk", "disconnect", "cancel", "void"}
            else 2
        )
    )


@pytest.mark.parametrize(
    "case",
    [
        "auth_first",
        "absent",
        "chunked",
        "understated",
        "oversized_chunk",
        "exact",
        "one_over",
        "void",
    ],
)
@private_transaction_failures
def test_real_route_streams_and_stops_before_draining(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    setup = transaction_api_setup
    boundary()
    transport = setup.client._transport
    original = cast(Any, transport).app
    received = [0]
    raw = json.dumps(data(setup).model_dump(mode="json")).encode()
    exact = b" " * (65536 - len(raw)) + raw
    chunks = [b"x" * 40000, b"x" * 40000, b"never-drained"]
    if case == "oversized_chunk":
        chunks = [b"x" * 65537, b"never-drained"]
    elif case == "exact":
        chunks = [exact[:40000], exact[40000:]]
    elif case == "one_over":
        chunks = [exact, b"x", b"never-drained"]
    elif case == "void":
        chunks = [b"x", b"never-drained"]

    async def application(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await original(scope, receive, send)
            return
        # Real auth/role/handler/ASGI execution, with only transport chunking
        # controlled. Remove auto-HTTPX length to exercise a genuinely absent hint.
        if case in {"absent", "chunked"}:
            scope = {
                **scope,
                "headers": [
                    (key, value)
                    for key, value in scope["headers"]
                    if key.lower() != b"content-length"
                ],
            }

        async def streamed_receive() -> dict[str, Any]:
            index = received[0]
            received[0] += 1
            return {
                "type": "http.request",
                "body": chunks[index],
                "more_body": index < len(chunks) - 1,
            }

        await original(scope, streamed_receive, send)

    key = create(setup) if case == "void" else None
    # Create the void target before replacing its transport body.
    monkeypatch.setattr(transport, "app", application)
    received[0] = 0
    headers = (
        {}
        if case == "auth_first"
        else auth_headers(setup.token_for(subject=setup.pair.a.subject))
    )
    headers["Content-Type"] = "application/json"
    if case == "understated":
        headers["Content-Length"] = "1"
    if case == "chunked":
        headers["Transfer-Encoding"] = "chunked"
    before = snapshot_aggregate_database(setup.engine)
    response = call(
        setup, "POST", key=key, void=case == "void", headers=headers, content=b"x"
    )
    ensure(
        response.status_code
        == (
            401
            if case == "auth_first"
            else 201
            if case == "exact"
            else 422
            if case == "void"
            else 413
        )
    )
    ensure(
        received[0]
        == (
            0
            if case == "auth_first"
            else 1
            if case in {"oversized_chunk", "void"}
            else 2
        )
    )
    if case != "exact":
        ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_non_list_queries_void_body_and_ignored_get_body(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = create(setup)
    ensure(call(setup, key=key, content=b"not JSON").status_code == 200)
    for method, target, void in (
        ("POST", None, False),
        ("GET", key, False),
        ("PATCH", key, False),
        ("POST", key, True),
    ):
        response = setup.client.request(
            method,
            path(setup, target, void=void) + "?status=all",
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
            content=b"{}",
        )
        ensure(response.status_code == 422)
    ensure(call(setup, "POST", key=key, void=True, content=b" ").status_code == 422)


@pytest.mark.parametrize(
    "case", ["total", "category", "payment", "voided", "state", "audit", "availability"]
)
@private_transaction_failures
def test_http_fixed_error_mapping_and_complete_rollback(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    setup = transaction_api_setup
    service = services()
    key = create(setup)
    desired: dict[str, Any] = {"notes": "Private HTTP failure note"}
    expected = {
        "total": (422, "allocation_total_mismatch"),
        "category": (422, "allocation_category_ineligible"),
        "payment": (422, "payment_method_ineligible"),
        "voided": (409, "transaction_voided"),
        "state": (409, "transaction_state_conflict"),
        "audit": (500, "internal_error"),
        "availability": (503, "transaction_unavailable"),
    }[case]
    if case in {"total", "category"}:
        desired["allocations"] = [
            {
                "category_id": str(
                    setup.categories["a"][2 if case == "category" else 0]
                ),
                "amount": "11" if case == "total" else "12",
            }
        ]
    elif case == "payment":
        desired["payment_method_id"] = str(
            setup.payments.commit_method(
                ledger_id=setup.pair.a.ledger_id, type="cash", active=False
            )
        )
    elif case == "voided":
        call(setup, "POST", key=key, void=True)
    elif case == "state":
        key = setup.commit_parent()
    elif case in {"audit", "availability"}:

        def fail(**kwargs: Any) -> None:
            if case == "availability":
                kwargs["connection"].exec_driver_sql(
                    "SET LOCAL statement_timeout='5ms'"
                )
                kwargs["connection"].exec_driver_sql("SELECT pg_sleep(1)")
            raise RuntimeError("Synthetic private HTTP audit defect")

        monkeypatch.setattr(service, "insert_transaction_audit", fail)
    before = snapshot_aggregate_database(setup.engine)
    response = call(setup, "PATCH", key=key, json=desired)
    ensure(response.status_code == expected[0])
    ensure(
        (response.status_code, response.json()["error"]["code"]) == expected
        and response.json()["error"]["details"] == {}
    )
    ensure(
        response.headers["Cache-Control"] == "no-store"
        and "WWW-Authenticate" not in response.headers
    )
    ensure((response.headers.get("Retry-After") == "1") == (case == "availability"))
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_http_response_construction_waits_for_commit(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = transaction_api_setup
    boundary()
    entered, resume = Event(), Event()
    constructed: list[int] = []
    sent: list[int] = []
    original_commit, original_response = (
        resource_engine(setup).dialect.do_commit,
        getattr(http_responses, "Response"),
    )

    def commit(driver: Any) -> None:
        current = import_module("transaction_api_support")._operation.get()
        if current is not None and current.outcome == "active":
            entered.set()
            if not resume.wait(4):
                raise RuntimeError("Synthetic HTTP commit gate timed out")
        original_commit(driver)

    def response(*args: Any, **kwargs: Any) -> Any:
        constructed.append(kwargs.get("status_code", 200))
        return original_response(*args, **kwargs)

    monkeypatch.setattr(resource_engine(setup).dialect, "do_commit", commit)
    monkeypatch.setattr(http_responses, "Response", response)
    transport = setup.client._transport
    original_app = cast(Any, transport).app

    async def observed_app(scope: Any, receive: Any, send: Any) -> None:
        async def observed_send(message: Any) -> None:
            if message["type"] == "http.response.start":
                sent.append(message["status"])
            await send(message)

        await original_app(scope, receive, observed_send)

    monkeypatch.setattr(transport, "app", observed_app)
    before = snapshot_aggregate_database(setup.engine)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            call, setup, "POST", json=data(setup).model_dump(mode="json")
        )
        try:
            ensure(
                entered.wait(3) and not future.done() and not constructed and not sent
            )
            ensure(snapshot_aggregate_database(setup.engine) == before)
        finally:
            resume.set()
        ensure(
            future.result(timeout=12).status_code == 201
            and constructed == [201]
            and sent == [201]
        )


@private_transaction_failures
def test_worker_task_cancellation_is_never_mapped_to_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http = boundary()

    async def cancelled(worker: Any) -> Any:
        raise asyncio.CancelledError()

    monkeypatch.setattr(http_session, "run_in_threadpool", cancelled)
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(http.run_transaction_operation(request, lambda session: None))


@private_transaction_failures
def test_post_commit_response_defect_is_safe_and_does_not_compensate(
    transaction_api_setup: AggregateSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = transaction_api_setup
    boundary()

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Synthetic private response defect")

    with monkeypatch.context() as patch:
        patch.setattr(http_responses, "Response", fail)
        response = call(setup, "POST", json=data(setup).model_dump(mode="json"))
    ensure(
        response.status_code == 500
        and response.headers["Cache-Control"] == "no-store"
        and "Location" not in response.headers
    )
    ensure(
        response.json()
        == {
            "error": {
                "code": "internal_error",
                "message": "Internal error.",
                "details": {},
            }
        }
    )
    ensure(
        len(setup.ownership.parents)
        == len(setup.ownership.allocations)
        == len(setup.ownership.audits)
        == 1
    )
    response = call(setup, "POST", json=data(setup).model_dump(mode="json"))
    ensure(response.status_code == 201 and len(setup.ownership.parents) == 2)


@pytest.mark.parametrize(
    "phase", ["internal_before_commit", "unavailable_before_commit", "lost_ack"]
)
@private_transaction_failures
def test_http_unconfirmed_commit_has_no_success_or_cleanup_authority(
    transaction_api_setup: AggregateSetup,
    request: pytest.FixtureRequest,
    phase: str,
) -> None:
    from app.main import create_app

    template = transaction_api_setup
    support = import_module("transaction_api_support")
    with owned_database(template.engine) as engine:
        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            with engine.begin() as connection:
                category = scenario.insert_category(
                    connection,
                    ledger_id=pair.a.ledger_id,
                    name="Private commit category",
                    direction_scope="both",
                )
            owner = support.AggregateOwnership(scenario)
            app = create_app(
                auth_settings=request.getfixturevalue("auth_settings"),
                provisioning_settings=ProvisioningSettings(
                    database_url=SecretStr(
                        engine.url.render_as_string(hide_password=False)
                    ),
                    default_ledger_timezone="America/Chicago",
                ),
                auth_transport=httpx.MockTransport(
                    lambda _: httpx.Response(
                        200,
                        json={
                            "keys": [request.getfixturevalue("signing_keys")[0].jwk()]
                        },
                    )
                ),
            )
            with TestClient(app) as client:
                setup = replace(
                    template,
                    scenario=scenario,
                    pair=pair,
                    client=client,
                    ownership=owner,
                    payments=Methods(scenario),
                    categories={"a": (category,)},
                )
                operation_engine = resource_engine(setup)
                original = operation_engine.dialect.do_commit

                def commit(driver: Any) -> None:
                    current = support._operation.get()
                    if current is None or current.outcome != "active":
                        original(driver)
                        return
                    if phase == "unavailable_before_commit":
                        from sqlalchemy import text

                        raw = getattr(driver, "driver_connection", driver)
                        with engine.connect() as observer:
                            ensure(
                                observer.scalar(
                                    text("SELECT pg_terminate_backend(:pid)"),
                                    {"pid": raw.info.backend_pid},
                                )
                                is True
                            )
                        original(driver)
                        raise RuntimeError("Synthetic termination did not fail commit")
                    if phase == "lost_ack":
                        original(driver)
                    raise RuntimeError(
                        "Synthetic private commit acknowledgement failure"
                    )

                before = snapshot_aggregate_database(engine)
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(operation_engine.dialect, "do_commit", commit)
                    with support.observe_mutation(operation_engine) as witness:
                        witness.expect_identity(
                            ledger_id=pair.a.ledger_id,
                            user_id=pair.a.user_id,
                            event_type="transaction.created",
                        )
                        response = client.post(
                            path(setup),
                            headers=auth_headers(
                                setup.token_for(subject=pair.a.subject)
                            ),
                            json=data(setup).model_dump(mode="json"),
                        )
                        ensure(witness.outcome == "uncertain")
                        with pytest.raises(ValueError):
                            owner.reconcile(witness)
                ensure(
                    response.status_code
                    == (503 if phase == "unavailable_before_commit" else 500)
                )
                ensure(
                    response.headers["Cache-Control"] == "no-store"
                    and "Location" not in response.headers
                    and response.json()["error"]["details"] == {}
                )
                ensure(not owner.parents and not owner.allocations and not owner.audits)
                after = snapshot_aggregate_database(engine)
                if phase == "lost_ack":
                    ensure(
                        after.rows[:5] == before.rows[:5]
                        and all(len(rows) == 1 for rows in after.rows[5:])
                    )
                    with pytest.raises(ValueError):
                        owner.cleanup()
                    ensure(snapshot_aggregate_database(engine) == after)
                else:
                    ensure(after == before)
        finally:
            scenario._close()


@private_transaction_failures
def test_openapi_exact_operations_and_strict_public_contracts() -> None:
    boundary()
    from app.main import create_app

    document = create_app().openapi()
    root = "/api/v1/ledgers/{ledger_id}/transactions"
    ensure(
        {
            path: set(methods)
            for path, methods in document["paths"].items()
            if path == root or path.startswith(root + "/")
        }
        == {
            root: {"get", "post"},
            root + "/{transaction_id}": {"get", "patch"},
            root + "/{transaction_id}/void": {"post"},
            root + "/{transaction_id}/items/{item_id}": {"patch", "delete"},
            root + "/{transaction_id}/relations": {"get", "post"},
            root + "/{transaction_id}/relations/{relation_id}": {"delete"},
            root + "/{transaction_id}/suggestions": {"get"},
            root + "/{transaction_id}/suggestions/dismiss": {"post"},
            root + "/{transaction_id}/evidence": {"get"},
            root + "/{transaction_id}/evidence/{bundle_id}": {"put", "delete"},
        }
    )
    schemas = document["components"]["schemas"]
    for name in ("TransactionCreate", "TransactionPatch"):
        schema = document["paths"][
            root if name == "TransactionCreate" else root + "/{transaction_id}"
        ]["post" if name == "TransactionCreate" else "patch"]["requestBody"]["content"][
            "application/json"
        ]["schema"]
        ensure(schema["additionalProperties"] is False)
        ensure(
            not (
                {
                    "ledger_id",
                    "created_by_user_id",
                    "status",
                    "source",
                    "confidence",
                    "user_confirmed",
                }
                & schema["properties"].keys()
            )
        )
        money = schema["properties"]["amount"]
        ensure(money.get("type") == "string" and "pattern" in money)
    ensure(
        set(
            document["paths"][root]["post"]["requestBody"]["content"][
                "application/json"
            ]["schema"]["required"]
        )
        == {
            "direction",
            "transaction_kind",
            "amount",
            "currency",
            "occurred_on",
            "allocations",
        }
    )
    ensure(
        set(schemas["TransactionSummary"]["properties"]).isdisjoint(
            {"notes", "allocations", "ledger_id", "created_by_user_id"}
        )
    )
    ensure(
        {
            parameter["name"]
            for parameter in document["paths"][root]["get"]["parameters"]
            if parameter["in"] == "query"
        }
        == {
            "date_from",
            "date_to",
            "direction",
            "kind",
            "status",
            "category_id",
            "payment_method_id",
            "merchant_id",
            "merchant_q",
            "amount_min",
            "amount_max",
            "has_evidence",
            "reimbursement",
            "refund_linked",
            "limit",
            "cursor",
        }
    )
