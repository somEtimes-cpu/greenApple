"""Real JWT/ledger report boundary; private values stay inside protected work."""

import asyncio
from datetime import date
from decimal import Decimal
from importlib import import_module
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, event, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError, TimeoutError
from sqlalchemy.orm import Session
from tenant_support import (
    assert_no_foreign_ids,
    assert_same_private_not_found,
    auth_headers,
)
from test_transaction_api_writes_postgres import data, save
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from app.models import Category

pytest_plugins = ["transaction_support", "transaction_api_support"]


def report_path(ledger_id: UUID | str) -> str:
    return f"/api/v1/ledgers/{ledger_id}/reports/monthly"


def resource_engine(setup: AggregateSetup) -> Engine:
    return cast(Engine, cast(FastAPI, setup.client.app).state.provisioning_engine)


def fixed_error(
    response: httpx.Response, *, status: int, code: str, message: str
) -> None:
    ensure(
        response.status_code == status
        and response.json()
        == {"error": {"code": code, "message": message, "details": {}}}
        and response.headers.get("Cache-Control") == "no-store"
        and response.headers.get("Content-Type") == "application/json"
        and "Location" not in response.headers
    )


@private_transaction_failures
def test_monthly_report_route_contract(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    before = snapshot_aggregate_database(setup.engine)
    response = setup.client.get(
        report_path(setup.pair.a.ledger_id),
        params={"month": "2026-09"},
        headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
    )
    ensure(response.status_code == 200)
    ensure(
        response.json()
        == {"month": "2026-09", "transaction_count": "0", "currencies": []}
        and response.headers.get("Cache-Control") == "no-store"
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_success_emits_no_business_or_audit_writes(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    save(setup, desired=data(setup, occurred_on="2026-09-01"))
    before = snapshot_aggregate_database(setup.engine)
    writes: list[None] = []

    def observe(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if context.isinsert or context.isupdate or context.isdelete:
            writes.append(None)

    engine = resource_engine(setup)
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = setup.client.get(
            report_path(setup.pair.a.ledger_id),
            params={"month": "2026-09"},
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
        )
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    ensure(response.status_code == 200 and not writes)
    ensure(response.headers.get("Cache-Control") == "no-store")
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
@private_transaction_failures
def test_report_roles_and_private_denials(
    transaction_api_setup: AggregateSetup,
    caplog: pytest.LogCaptureFixture,
    role: Literal["owner", "editor", "viewer"],
) -> None:
    setup = transaction_api_setup
    own = save(
        setup,
        desired=data(
            setup,
            occurred_on="2026-09-01",
            amount="12.0001",
            allocations=[
                {"category_id": setup.categories["a"][0], "amount": "7.0001"},
                {"category_id": setup.categories["a"][1], "amount": "5.0000"},
            ],
        ),
    ).transaction_id
    foreign = save(
        setup,
        actor="b",
        desired=data(
            setup,
            "b",
            occurred_on="2026-09-30",
            amount="91.0002",
            allocations=[
                {"category_id": setup.categories["b"][0], "amount": "91.0002"},
            ],
        ),
    ).transaction_id
    with setup.engine.begin() as connection:
        for actor, name in (("a", "Private report A"), ("b", "Private report B")):
            connection.execute(
                update(Category)
                .where(Category.id == setup.categories[actor][0])
                .values(name=name)
            )
    a_categories: list[dict[str, Any]] = [
        {
            "category_id": str(setup.categories["a"][0]),
            "name": "Private report A",
            "direction_scope": "both",
            "is_active": True,
            "is_unclassified": False,
            "inflows": "0.0000",
            "outflows": "7.0001",
            "net": "-7.0001",
        },
        {
            "category_id": str(setup.categories["a"][1]),
            "name": "Private outflow category",
            "direction_scope": "outflow",
            "is_active": True,
            "is_unclassified": False,
            "inflows": "0.0000",
            "outflows": "5.0000",
            "net": "-5.0000",
        },
    ]
    a_categories.sort(key=lambda row: row["category_id"])
    expected = {
        "a": {
            "month": "2026-09",
            "transaction_count": "1",
            "currencies": [
                {
                    "currency": "USD",
                    "transaction_count": "1",
                    "inflows": "0.0000",
                    "outflows": "12.0001",
                    "net": "-12.0001",
                    "categories": a_categories,
                }
            ],
        },
        "b": {
            "month": "2026-09",
            "transaction_count": "1",
            "currencies": [
                {
                    "currency": "USD",
                    "transaction_count": "1",
                    "inflows": "0.0000",
                    "outflows": "91.0002",
                    "net": "-91.0002",
                    "categories": [
                        {
                            "category_id": str(setup.categories["b"][0]),
                            "name": "Private report B",
                            "direction_scope": "both",
                            "is_active": True,
                            "is_unclassified": False,
                            "inflows": "0.0000",
                            "outflows": "91.0002",
                            "net": "-91.0002",
                        }
                    ],
                }
            ],
        },
    }
    for tenant in (setup.pair.a, setup.pair.b):
        setup.scenario.commit_role_change(
            user_id=tenant.user_id, ledger_id=tenant.ledger_id, role=role
        )
    before = snapshot_aggregate_database(setup.engine)
    for actor, tenant, stranger, foreign_key, forbidden_label in (
        ("a", setup.pair.a, setup.pair.b, foreign, "Private report B"),
        ("b", setup.pair.b, setup.pair.a, own, "Private report A"),
    ):
        headers = auth_headers(setup.token_for(subject=tenant.subject))
        response = setup.client.get(
            report_path(tenant.ledger_id), params={"month": "2026-09"}, headers=headers
        )
        ensure(response.status_code == 200 and response.json() == expected[actor])
        ensure(response.headers.get("Cache-Control") == "no-store")
        assert_no_foreign_ids(
            response.json(),
            forbidden=(
                stranger.user_id,
                stranger.ledger_id,
                foreign_key,
                *setup.categories["b" if actor == "a" else "a"],
            ),
        )
        ensure(forbidden_label not in response.text)
        denied = setup.client.get(
            report_path(stranger.ledger_id),
            params={"month": "2026-09"},
            headers=headers,
        )
        missing = setup.client.get(
            report_path(uuid4()), params={"month": "2026-09"}, headers=headers
        )
        assert_same_private_not_found(denied, missing)
    ensure(
        all(
            value not in caplog.text
            for value in (
                "Private report A",
                "Private report B",
                "12.0001",
                "91.0002",
                "2026-09",
                str(own),
                str(foreign),
                str(setup.pair.a.ledger_id),
                str(setup.pair.b.ledger_id),
            )
        )
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_same_token_revocation(transaction_api_setup: AggregateSetup) -> None:
    setup = transaction_api_setup
    shared = setup.pair.shared_ledger_id
    ensure(shared is not None)
    assert shared is not None
    setup.commit_parent(
        ledger_id=shared, occurred_on=date(2026, 9, 10), amount=Decimal("0")
    )
    headers = auth_headers(setup.token_for(subject=setup.pair.b.subject))
    expected = {
        "month": "2026-09",
        "transaction_count": "1",
        "currencies": [
            {
                "currency": "USD",
                "transaction_count": "1",
                "inflows": "0.0000",
                "outflows": "0.0000",
                "net": "0.0000",
                "categories": [],
            }
        ],
    }
    roles: tuple[Literal["owner", "editor", "viewer"], ...] = (
        "owner",
        "editor",
        "viewer",
    )
    for role in roles:
        setup.scenario.commit_role_change(
            user_id=setup.pair.b.user_id, ledger_id=shared, role=role
        )
        before = snapshot_aggregate_database(setup.engine)
        response = setup.client.get(
            report_path(shared), params={"month": "2026-09"}, headers=headers
        )
        ensure(response.status_code == 200 and response.json() == expected)
        ensure(response.headers.get("Cache-Control") == "no-store")
        ensure(snapshot_aggregate_database(setup.engine) == before)
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.b.user_id, ledger_id=shared
    )
    before = snapshot_aggregate_database(setup.engine)
    denied = setup.client.get(
        report_path(shared), params={"month": "2026-09"}, headers=headers
    )
    missing = setup.client.get(
        report_path(uuid4()), params={"month": "2026-09"}, headers=headers
    )
    assert_same_private_not_found(denied, missing)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case", ["malformed", "duplicate", "unknown", "missing", "oversized", "body"]
)
@private_transaction_failures
def test_report_auth_first_and_no_writes(
    transaction_api_setup: AggregateSetup,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    case: str,
) -> None:
    setup = transaction_api_setup
    valid = auth_headers(setup.token_for(subject=setup.pair.a.subject))
    unknown = auth_headers(setup.token_for(subject="Private unknown report subject"))
    claims = request.getfixturevalue("claims")
    monkeypatch.setitem(claims, "iat", 0)
    monkeypatch.setitem(claims, "exp", 1)
    expired = auth_headers(setup.token_for(subject=setup.pair.a.subject))
    query = {
        "malformed": "month=2026-13-private-report-input",
        "duplicate": "month=2026-09&month=2026-10",
        "unknown": "month=2026-09&private_report_key=private_report_value",
        "missing": "",
        "oversized": "month=" + "9" * 4091,
        "body": "month=2026-09",
    }[case]
    body: dict[str, Any] = {"content": b"private report body"} if case == "body" else {}
    engine = resource_engine(setup)
    checkouts: list[None] = []
    writes: list[None] = []

    def checkout(*args: Any) -> None:
        checkouts.append(None)

    def sql(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.lstrip().split(None, 1)[0].upper() in {
            "INSERT",
            "UPDATE",
            "DELETE",
            "MERGE",
            "TRUNCATE",
            "CREATE",
            "ALTER",
            "DROP",
        }:
            writes.append(None)

    before = snapshot_aggregate_database(setup.engine)
    event.listen(engine, "checkout", checkout)
    event.listen(engine, "before_cursor_execute", sql)
    try:
        for ledger, headers, status, code, message, challenge in (
            (
                setup.pair.a.ledger_id,
                {},
                401,
                "authentication_required",
                "Authentication required or invalid.",
                "Bearer",
            ),
            (
                setup.pair.a.ledger_id,
                auth_headers("private-invalid-jwt"),
                401,
                "invalid_token",
                "Authentication required or invalid.",
                'Bearer error="invalid_token"',
            ),
            (
                setup.pair.a.ledger_id,
                expired,
                401,
                "invalid_token",
                "Authentication required or invalid.",
                'Bearer error="invalid_token"',
            ),
            (
                setup.pair.a.ledger_id,
                {"Authorization": "Bearer"},
                400,
                "invalid_request",
                "Authentication required or invalid.",
                'Bearer error="invalid_request"',
            ),
            ("invalid-ledger", valid, 404, "not_found", "Not found.", None),
            (setup.pair.b.ledger_id, valid, 404, "not_found", "Not found.", None),
            (uuid4(), valid, 404, "not_found", "Not found.", None),
            (setup.pair.a.ledger_id, unknown, 404, "not_found", "Not found.", None),
            (
                setup.pair.a.ledger_id,
                valid,
                422,
                "validation_error",
                "Invalid monthly report request.",
                None,
            ),
        ):
            previous = len(checkouts)
            response = setup.client.request(
                "GET",
                report_path(ledger) + ("?" + query if query else ""),
                headers=headers,
                **body,
            )
            fixed_error(response, status=status, code=code, message=message)
            ensure(response.headers.get("WWW-Authenticate") == challenge)
            ensure("Retry-After" not in response.headers)
            surface = response.text + repr(dict(response.headers)) + caplog.text
            ensure(
                all(
                    value not in surface
                    for value in (
                        "private-report-input",
                        "private_report_key",
                        "private_report_value",
                        "private report body",
                        "private-invalid-jwt",
                        valid["Authorization"].removeprefix("Bearer "),
                        expired["Authorization"].removeprefix("Bearer "),
                        str(setup.pair.a.ledger_id),
                        str(setup.pair.b.ledger_id),
                    )
                )
            )
            if status in {400, 401} or ledger == "invalid-ledger":
                ensure(len(checkouts) == previous)
            elif status == 422:
                # Only membership may acquire a connection before query rejection.
                ensure(len(checkouts) == previous + 1)
    finally:
        event.remove(engine, "before_cursor_execute", sql)
        event.remove(engine, "checkout", checkout)
    ensure(not writes and snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_inconsistent_parent_fails_without_partial_totals(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    save(setup, desired=data(setup, occurred_on="2026-09-01"))
    setup.commit_parent(occurred_on=date(2026, 9, 2))
    before = snapshot_aggregate_database(setup.engine)
    response = setup.client.get(
        report_path(setup.pair.a.ledger_id),
        params={"month": "2026-09"},
        headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
    )
    fixed_error(
        response,
        status=409,
        code="report_state_conflict",
        message="Stored transaction state requires correction.",
    )
    ensure("Retry-After" not in response.headers)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize(
    "case",
    [
        "timeout",
        "lock",
        "deadlock",
        "serialization",
        "shutdown",
        "capacity",
        "invalidated",
        "operational",
        "integrity",
        "programming",
        "pool_during_query",
        "defect",
    ],
)
@private_transaction_failures
def test_report_failure_privacy(
    transaction_api_setup: AggregateSetup, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    setup = transaction_api_setup
    save(setup, desired=data(setup, occurred_on="2026-09-01"))
    token = setup.token_for(subject=setup.pair.a.subject)
    secret = "private report SQL payload " + str(setup.pair.a.ledger_id) + " " + token
    originals: dict[str, Exception] = {
        "timeout": psycopg.errors.QueryCanceled(secret),
        "lock": psycopg.errors.LockNotAvailable(secret),
        "deadlock": psycopg.errors.DeadlockDetected(secret),
        "serialization": psycopg.errors.SerializationFailure(secret),
        "shutdown": psycopg.errors.AdminShutdown(secret),
        "capacity": psycopg.errors.TooManyConnections(secret),
        "invalidated": psycopg.OperationalError(secret),
        "operational": psycopg.OperationalError(secret),
    }
    error: Exception
    if case in originals:
        error = DBAPIError(
            "SELECT private_report_sql",
            {"private_parameter": secret},
            originals[case],
            connection_invalidated=case == "invalidated",
        )
    elif case == "integrity":
        error = IntegrityError("private_report_sql", {"key": secret}, Exception(secret))
    elif case == "programming":
        error = ProgrammingError(
            "private_report_sql", {"key": secret}, Exception(secret)
        )
    elif case == "pool_during_query":
        error = TimeoutError(secret)
    else:
        error = RuntimeError(secret)

    def fail(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "transactions" in statement.lower():
            raise error

    before = snapshot_aggregate_database(setup.engine)
    engine = resource_engine(setup)
    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = setup.client.get(
            report_path(setup.pair.a.ledger_id),
            params={"month": "2026-09"},
            headers=auth_headers(token),
        )
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    available = case in {
        "timeout",
        "lock",
        "deadlock",
        "serialization",
        "shutdown",
        "capacity",
        "invalidated",
    }
    fixed_error(
        response,
        status=503 if available else 500,
        code="report_unavailable" if available else "internal_error",
        message="Monthly report unavailable." if available else "Internal error.",
    )
    ensure(response.headers.get("Retry-After") == ("1" if available else None))
    ensure("WWW-Authenticate" not in response.headers)
    surface = response.text + repr(dict(response.headers)) + caplog.text
    ensure(
        all(
            value not in surface
            for value in (
                secret,
                token,
                "private_report_sql",
                "private_parameter",
                "2026-09",
                str(setup.pair.a.ledger_id),
                str(setup.categories["a"][0]),
            )
        )
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_preserves_service_role_denial(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import report_http
    from app.auth.ledger import InsufficientLedgerRole

    setup = transaction_api_setup

    def denied(**kwargs: Any) -> bytes:
        raise InsufficientLedgerRole

    before = snapshot_aggregate_database(setup.engine)
    with monkeypatch.context() as patch:
        patch.setattr(report_http, "get_monthly_report", denied)
        response = setup.client.get(
            report_path(setup.pair.a.ledger_id),
            params={"month": "2026-09"},
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
        )
    fixed_error(
        response,
        status=403,
        code="insufficient_ledger_role",
        message="Insufficient ledger permission.",
    )
    ensure("Retry-After" not in response.headers)
    ensure("WWW-Authenticate" not in response.headers)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("case", ["pool", "connection", "defect"])
@private_transaction_failures
def test_report_connection_acquisition_mapping(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from app import report_http

    setup = transaction_api_setup

    class AcquisitionFailure(Session):
        def connection(self, *args: Any, **kwargs: Any) -> Any:
            if case == "pool":
                raise TimeoutError("Private report acquisition")
            if case == "connection":
                raise DBAPIError(
                    "Private report acquisition",
                    {},
                    psycopg.OperationalError("Private report acquisition"),
                )
            raise RuntimeError("Private report acquisition")

    before = snapshot_aggregate_database(setup.engine)
    with monkeypatch.context() as patch:
        patch.setattr(report_http, "Session", AcquisitionFailure)
        response = setup.client.get(
            report_path(setup.pair.a.ledger_id),
            params={"month": "2026-09"},
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
        )
    available = case != "defect"
    fixed_error(
        response,
        status=503 if available else 500,
        code="report_unavailable" if available else "internal_error",
        message="Monthly report unavailable." if available else "Internal error.",
    )
    ensure(response.headers.get("Retry-After") == ("1" if available else None))
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("case", ["availability", "defect"])
@private_transaction_failures
def test_report_read_commit_failure_never_publishes(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    before = snapshot_aggregate_database(setup.engine)
    report_connections: set[int] = set()

    def mark_report(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "transactions" in statement.lower():
            report_connections.add(id(connection))

    def fail(connection: Any) -> None:
        # Authorization also commits; fail only after real report data was read.
        if id(connection) not in report_connections:
            return
        if case == "availability":
            raise DBAPIError(
                "Private report completion",
                {},
                psycopg.errors.SerializationFailure("Private report completion"),
            )
        raise RuntimeError("Private report completion")

    engine = resource_engine(setup)
    event.listen(engine, "after_cursor_execute", mark_report)
    event.listen(engine, "commit", fail)
    try:
        response = setup.client.get(
            report_path(setup.pair.a.ledger_id),
            params={"month": "2026-09"},
            headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
        )
    finally:
        event.remove(engine, "commit", fail)
        event.remove(engine, "after_cursor_execute", mark_report)
    available = case == "availability"
    fixed_error(
        response,
        status=503 if available else 500,
        code="report_unavailable" if available else "internal_error",
        message="Monthly report unavailable." if available else "Internal error.",
    )
    ensure(response.headers.get("Retry-After") == ("1" if available else None))
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_worker_cancellation_propagates(
    transaction_api_setup: AggregateSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    report_http = import_module("app.report_http")
    setup = transaction_api_setup
    token = setup.token_for(subject=setup.pair.a.subject)
    before = snapshot_aggregate_database(setup.engine)

    async def cancelled(worker: Any) -> Any:
        raise asyncio.CancelledError()

    async def request() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=setup.client.app),
            base_url="http://testserver",
        ) as client:
            await client.get(
                report_path(setup.pair.a.ledger_id),
                params={"month": "2026-09"},
                headers=auth_headers(token),
            )

    with monkeypatch.context() as patch:
        patch.setattr(report_http, "run_in_threadpool", cancelled)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(request())
    ensure(snapshot_aggregate_database(setup.engine) == before)
