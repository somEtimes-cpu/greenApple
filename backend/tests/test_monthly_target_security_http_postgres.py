"""Real target HTTP boundaries with private authenticated fixture failures."""

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib import import_module
from threading import Event
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from monthly_target_support import (
    TargetMutationWitness,
    TargetSetup,
    TargetSnapshot,
    observe_mutation,
    snapshot_targets,
    target_path,
)
from sqlalchemy import Engine, event, insert, text
from starlette.requests import ClientDisconnect
from tenant_support import assert_same_private_not_found, auth_headers
from transaction_api_support import AggregateSnapshot, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from app.auth.settings import AuthSettings
from app.http import session as http_session
from app.main import create_app
from app.models import User
from app.provisioning.settings import ProvisioningSettings

pytest_plugins = [
    "transaction_support",
    "transaction_api_support",
    "monthly_target_support",
]


@private_transaction_failures
def test_target_route_selected_pair(monthly_target_setup: TargetSetup) -> None:
    setup = monthly_target_setup.base
    response = setup.client.get(
        target_path(setup.pair.a.ledger_id),
        params={"month": "2026-09", "currency": "USD"},
        headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
    )
    ensure(response.status_code == 200)
    ensure(response.json() == {"month": "2026-09", "currency": "USD", "target": None})
    ensure(response.headers.get("Cache-Control") == "no-store")


def resource_engine(setup: TargetSetup) -> Engine:
    return cast(Engine, cast(FastAPI, setup.base.client.app).state.provisioning_engine)


def snapshot(setup: TargetSetup) -> tuple[TargetSnapshot, AggregateSnapshot]:
    return (
        snapshot_targets(setup.base.engine),
        snapshot_aggregate_database(setup.base.engine),
    )


def data(**changes: Any) -> dict[str, Any]:
    return {
        "month": "2026-09",
        "currency": "USD",
        "target_amount": "4837.2196",
        "notes": "Fictional target note",
        **changes,
    }


def request_target(
    setup: TargetSetup,
    method: str,
    *,
    key: UUID | str | None = None,
    actor: str = "a",
    ledger_id: UUID | str | None = None,
    token: str | None = None,
    **kwargs: Any,
) -> httpx.Response:
    tenant = setup.base.pair.a if actor == "a" else setup.base.pair.b
    headers = kwargs.pop(
        "headers", auth_headers(token or setup.base.token_for(subject=tenant.subject))
    )
    return cast(
        httpx.Response,
        setup.base.client.request(
            method,
            target_path(ledger_id or tenant.ledger_id, key),
            headers=headers,
            **kwargs,
        ),
    )


def mutate(
    setup: TargetSetup,
    method: str = "POST",
    *,
    key: UUID | None = None,
    actor: str = "a",
    ledger_id: UUID | None = None,
    **kwargs: Any,
) -> httpx.Response:
    access = setup.base.access(actor, ledger_id=ledger_id)
    witness: TargetMutationWitness | None = None
    try:
        with observe_mutation(
            resource_engine(setup),
            access=access,
            target_id=key,
            event_type="monthly_target.created"
            if method == "POST"
            else "monthly_target.updated"
            if method == "PATCH"
            else "monthly_target.cleared",
        ) as witness:
            response = request_target(
                setup, method, key=key, actor=actor, ledger_id=ledger_id, **kwargs
            )
    finally:
        if witness is not None:
            setup.reconcile(witness)
    return response


def successful(response: httpx.Response, status: int = 200) -> None:
    ensure(response.status_code == status)
    ensure(response.headers.get("Cache-Control") == "no-store")
    ensure(response.headers.get("Content-Type") == "application/json")
    ensure("WWW-Authenticate" not in response.headers)


def target_payload(
    response: httpx.Response,
    *,
    status: int = 200,
    amount: str = "4837.2196",
    notes: str | None = "Fictional target note",
    month: str = "2026-09",
    currency: str = "USD",
) -> dict[str, Any]:
    successful(response, status)
    body = response.json()
    ensure(isinstance(body, dict))
    ensure(
        set(body)
        == {
            "id",
            "month",
            "currency",
            "target_amount",
            "notes",
            "created_at",
            "updated_at",
        }
    )
    ensure(str(UUID(body["id"])) == body["id"])
    ensure(
        (body["month"], body["currency"], body["target_amount"], body["notes"])
        == (month, currency, amount, notes)
    )
    for name in ("created_at", "updated_at"):
        ensure(
            re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z",
                body[name],
            )
            is not None
        )
        ensure(datetime.fromisoformat(body[name]).utcoffset() is not None)
    return cast(dict[str, Any], body)


def fixed_error(
    response: httpx.Response,
    status: int,
    code: str,
    message: str,
    *,
    retry_after: str = "1",
) -> None:
    ensure(response.status_code == status)
    ensure(
        response.json() == {"error": {"code": code, "message": message, "details": {}}}
    )
    ensure(response.headers.get("Cache-Control") == "no-store")
    ensure(response.headers.get("Content-Type") == "application/json")
    ensure("Location" not in response.headers)
    if status not in {400, 401}:
        ensure("WWW-Authenticate" not in response.headers)
    ensure(
        response.headers.get("Retry-After") == (retry_after if status == 503 else None)
    )


@private_transaction_failures
def test_target_real_roles_and_revocation(monthly_target_setup: TargetSetup) -> None:
    setup = monthly_target_setup
    for actor in ("a", "b"):
        other = setup.base.pair.b if actor == "a" else setup.base.pair.a
        created = target_payload(mutate(setup, actor=actor, json=data()), status=201)
        key = UUID(created["id"])
        read = request_target(
            setup, "GET", actor=actor, params={"month": "2026-09", "currency": "USD"}
        )
        successful(read)
        ensure(
            read.json() == {"month": "2026-09", "currency": "USD", "target": created}
        )
        for method in ("GET", "POST", "PATCH", "DELETE"):
            before = snapshot(setup)
            if method == "GET":
                denied = request_target(
                    setup,
                    method,
                    actor=actor,
                    ledger_id=other.ledger_id,
                    key=None,
                    params={"month": "2026-09", "currency": "USD"},
                )
            elif method == "POST":
                denied = request_target(
                    setup,
                    method,
                    actor=actor,
                    ledger_id=other.ledger_id,
                    key=None,
                    json=data(),
                )
            elif method == "PATCH":
                denied = request_target(
                    setup,
                    method,
                    actor=actor,
                    ledger_id=other.ledger_id,
                    key=key,
                    json={"notes": "Fictional denied note"},
                )
            else:
                denied = request_target(
                    setup, method, actor=actor, ledger_id=other.ledger_id, key=key
                )
            fixed_error(denied, 404, "not_found", "Not found.")
            missing = request_target(
                setup,
                method,
                actor=actor,
                ledger_id=uuid4(),
                key=key if method in {"PATCH", "DELETE"} else None,
            )
            assert_same_private_not_found(denied, missing)
            ensure(snapshot(setup) == before)
        updated = target_payload(
            mutate(setup, "PATCH", actor=actor, key=key, json={"notes": None}),
            notes=None,
        )
        ensure(
            updated["id"] == created["id"]
            and updated["created_at"] == created["created_at"]
        )
        cleared = mutate(setup, "DELETE", actor=actor, key=key)
        successful(cleared)
        ensure(cleared.json() == {"cleared": True})

    shared = setup.base.pair.shared_ledger_id
    ensure(shared is not None)
    editor = setup.base.token_for(subject=setup.base.pair.a.subject)
    viewer = setup.base.token_for(subject=setup.base.pair.b.subject)
    created = target_payload(
        mutate(setup, ledger_id=shared, token=editor, json=data()), status=201
    )
    key = UUID(created["id"])
    for token in (viewer, editor):
        read = request_target(
            setup,
            "GET",
            ledger_id=shared,
            token=token,
            params={"month": "2026-09", "currency": "USD"},
        )
        successful(read)
        ensure(
            read.json() == {"month": "2026-09", "currency": "USD", "target": created}
        )
    target_payload(
        mutate(
            setup,
            "PATCH",
            ledger_id=shared,
            token=editor,
            key=key,
            json={"notes": None},
        ),
        notes=None,
    )
    cleared = mutate(setup, "DELETE", ledger_id=shared, token=editor, key=key)
    successful(cleared)
    ensure(cleared.json() == {"cleared": True})
    created = target_payload(
        mutate(setup, ledger_id=shared, token=editor, json=data()), status=201
    )
    key = UUID(created["id"])
    for token in (viewer, editor):
        if token == editor:
            setup.base.scenario.commit_role_change(
                user_id=setup.base.pair.a.user_id,
                ledger_id=cast(UUID, shared),
                role="viewer",
            )
        before = snapshot(setup)
        for method in ("POST", "PATCH", "DELETE"):
            denied = request_target(
                setup,
                method,
                ledger_id=shared,
                token=token,
                key=key if method != "POST" else None,
                content=b"not JSON",
            )
            fixed_error(
                denied,
                403,
                "insufficient_ledger_role",
                "Insufficient ledger permission.",
            )
        read = request_target(
            setup,
            "GET",
            ledger_id=shared,
            token=token,
            params={"month": "2026-09", "currency": "USD"},
        )
        successful(read)
        ensure(
            read.json() == {"month": "2026-09", "currency": "USD", "target": created}
        )
        ensure(snapshot(setup) == before)
    setup.base.scenario.commit_membership_removal(
        user_id=setup.base.pair.a.user_id, ledger_id=cast(UUID, shared)
    )
    before = snapshot(setup)
    for method in ("GET", "POST", "PATCH", "DELETE"):
        denied = request_target(
            setup,
            method,
            ledger_id=shared,
            token=editor,
            key=key if method in {"PATCH", "DELETE"} else None,
        )
        fixed_error(denied, 404, "not_found", "Not found.")
    ensure(snapshot(setup) == before)


@private_transaction_failures
def test_target_foreign_and_missing_item_are_equal(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    keys = {
        actor: UUID(
            target_payload(mutate(setup, actor=actor, json=data()), status=201)["id"]
        )
        for actor in ("a", "b")
    }
    before = snapshot(setup)
    for actor in ("a", "b"):
        foreign = keys["b" if actor == "a" else "a"]
        for method in ("PATCH", "DELETE"):
            responses = [
                request_target(
                    setup,
                    method,
                    actor=actor,
                    key=key,
                    json={"notes": "Fictional forbidden"},
                )
                if method == "PATCH"
                else request_target(setup, method, actor=actor, key=key)
                for key in (foreign, uuid4(), "malformed", foreign.hex, foreign.urn)
            ]
            for response in responses:
                fixed_error(response, 404, "not_found", "Not found.")
                assert_same_private_not_found(response, responses[0])
            ensure(snapshot(setup) == before)


@private_transaction_failures
def test_target_auth_precedes_parsing(
    monthly_target_setup: TargetSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = monthly_target_setup
    http = import_module("app.monthly_targets.http")
    parsed: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        parsed.append("called")
        raise RuntimeError("Target parser must not run")

    for name in (
        "_selection",
        "path_uuid",
        "no_query",
        "read_empty_body",
        "_read_body",
        "parse_json_body",
    ):
        monkeypatch.setattr(http, name, forbidden)
    owner = setup.base.token_for(subject=setup.base.pair.a.subject)
    viewer = setup.base.token_for(subject=setup.base.pair.b.subject)
    before = snapshot(setup)
    for method in ("GET", "POST", "PATCH", "DELETE"):
        for case in ("missing", "invalid", "duplicate", "foreign", "unknown", "viewer"):
            if case == "viewer" and method == "GET":
                continue
            headers: Any = auth_headers(owner)
            ledger: UUID | str = setup.base.pair.a.ledger_id
            status, code, message = 404, "not_found", "Not found."
            if case == "missing":
                headers = {}
                status, code = 401, "authentication_required"
            elif case == "invalid":
                headers = auth_headers("fictional.invalid.token")
                status, code = 401, "invalid_token"
            elif case == "duplicate":
                headers = [("Authorization", "Bearer " + owner)] * 2
                status, code = 400, "invalid_request"
            elif case == "foreign":
                ledger = setup.base.pair.b.ledger_id
            elif case == "unknown":
                headers = auth_headers(
                    setup.base.token_for(subject="fictional-unmapped-target-user")
                )
            else:
                ledger = cast(UUID, setup.base.pair.shared_ledger_id)
                headers = auth_headers(viewer)
                status, code, message = (
                    403,
                    "insufficient_ledger_role",
                    "Insufficient ledger permission.",
                )
            if status in {400, 401}:
                message = "Authentication required or invalid."
            response = request_target(
                setup,
                method,
                ledger_id=ledger,
                key="invalid-child" if method in {"PATCH", "DELETE"} else None,
                headers=headers,
                params={"unexpected": "invalid"},
                content=b"\xff{",
            )
            fixed_error(response, status, code, message)
            if status in {400, 401}:
                ensure(
                    response.headers.get("WWW-Authenticate")
                    == (
                        "Bearer"
                        if code == "authentication_required"
                        else f'Bearer error="{code}"'
                    )
                )
            ensure(not parsed)
            ensure(snapshot(setup) == before)


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
@pytest.mark.parametrize("phase", ["identity", "authorization"])
@private_transaction_failures
def test_target_upstream_availability_is_not_reclassified(
    monthly_target_setup: TargetSetup,
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    phase: str,
    method: str,
) -> None:
    setup = monthly_target_setup
    token = setup.base.token_for(subject=setup.base.pair.a.subject)
    path = target_path(
        setup.base.pair.a.ledger_id,
        "invalid-child" if method in {"PATCH", "DELETE"} else None,
    )
    before = snapshot(setup)
    if phase == "identity":
        app = create_app(
            auth_settings=auth_settings,
            provisioning_settings=provisioning_settings,
            auth_transport=httpx.MockTransport(lambda _: httpx.Response(503)),
        )
        with TestClient(app) as client:
            response = client.request(
                method,
                path,
                headers=auth_headers(token),
                params={"unexpected": "invalid"},
                content=b"\xff{",
            )
        retry = response.headers.get("Retry-After", "")
        ensure(
            re.fullmatch(r"[0-9]+", retry) is not None
            and 1 <= int(retry) <= auth_settings.jwks_refresh_cooldown_seconds
        )
        fixed_error(
            response,
            503,
            "identity_provider_unavailable",
            "Identity verification unavailable.",
            retry_after=retry,
        )
    else:
        engine = resource_engine(setup)
        reached = [False]

        def unavailable(
            connection: Any,
            cursor: Any,
            statement: Any,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if "ledger_memberships" in statement:
                reached[0] = True
                connection.exec_driver_sql("SET LOCAL statement_timeout='5ms'")
                connection.exec_driver_sql("SELECT pg_sleep(1)")

        event.listen(engine, "before_cursor_execute", unavailable)
        try:
            response = setup.base.client.request(
                method,
                path,
                headers=auth_headers(token),
                params={"unexpected": "invalid"},
                content=b"\xff{",
            )
        finally:
            event.remove(engine, "before_cursor_execute", unavailable)
        fixed_error(
            response, 503, "authorization_unavailable", "Authorization unavailable."
        )
        ensure(reached[0])
    ensure(snapshot(setup) == before)


@private_transaction_failures
def test_target_http_zero_notes_and_noop(monthly_target_setup: TargetSetup) -> None:
    setup = monthly_target_setup
    created = target_payload(
        mutate(setup, json=data(target_amount="0", notes="  Fictional target note  ")),
        status=201,
        amount="0.0000",
    )
    key = UUID(created["id"])
    before = snapshot(setup)
    selected = request_target(
        setup, "GET", params={"month": "2026-09", "currency": "USD"}
    )
    successful(selected)
    ensure(
        selected.json() == {"month": "2026-09", "currency": "USD", "target": created}
    )
    noop = target_payload(
        mutate(setup, "PATCH", key=key, json={"target_amount": "0.0000"}),
        amount="0.0000",
    )
    ensure(noop == created and snapshot(setup) == before)
    for supplied in (None, "   "):
        before_clear = snapshot(setup)
        cleared = target_payload(
            mutate(setup, "PATCH", key=key, json={"notes": supplied}),
            amount="0.0000",
            notes=None,
        )
        ensure(
            cleared["id"] == created["id"]
            and cleared["created_at"] == created["created_at"]
        )
        if supplied is not None:
            ensure(snapshot(setup) == before_clear)
    max_notes = "🪷" * 500
    target_payload(
        mutate(setup, "PATCH", key=key, json={"notes": max_notes}),
        amount="0.0000",
        notes=max_notes,
    )
    target_payload(
        mutate(setup, "PATCH", key=key, json={"target_amount": "999999999999999.9999"}),
        amount="999999999999999.9999",
        notes=max_notes,
    )
    ensure(len(setup.targets) == 1 and len(setup.audits) == 4)


@private_transaction_failures
def test_target_selected_pairs_and_optional_notes(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    expected: dict[tuple[str, str], dict[str, Any]] = {}
    for month, currency in (
        ("2026-09", "USD"),
        ("2026-09", "EUR"),
        ("2026-10", "USD"),
        ("0001-01", "JPY"),
        ("9999-12", "USD"),
    ):
        payload = data(month=month, currency=currency, target_amount="1.2345")
        del payload["notes"]
        expected[month, currency] = target_payload(
            mutate(setup, json=payload),
            status=201,
            month=month,
            currency=currency,
            amount="1.2345",
            notes=None,
        )
    before = snapshot(setup)
    for (month, currency), target in expected.items():
        selected = request_target(
            setup, "GET", params={"month": month, "currency": currency}
        )
        successful(selected)
        ensure(
            selected.json() == {"month": month, "currency": currency, "target": target}
        )
    empty = request_target(setup, "GET", params={"month": "2026-10", "currency": "EUR"})
    successful(empty)
    ensure(empty.json() == {"month": "2026-10", "currency": "EUR", "target": None})
    ensure(snapshot(setup) == before)


@pytest.mark.parametrize(
    "case",
    [
        "numeric",
        "boolean",
        "array",
        "null",
        "nan",
        "infinity",
        "exponent",
        "invalid_utf8",
        "deep",
        "duplicate",
        "nested_duplicate",
        "empty",
        "unknown",
        "authority",
        "missing",
        "bad_amount",
        "precision",
        "negative_zero",
        "leading_zero",
        "spaces",
        "too_large",
        "signed",
        "exponent_string",
        "grouped",
        "unicode_amount",
        "nan_string",
        "bad_month",
        "zero_month",
        "nonpadded_month",
        "long_year",
        "unicode_month",
        "bad_currency",
        "unknown_currency",
        "xts",
        "xxx",
        "long_notes",
        "control_notes",
        "surrogate_notes",
        "numeric_notes",
        "media",
        "missing_media",
        "charset",
        "encoding",
        "duplicate_media",
        "duplicate_encoding",
        "duplicate_length",
        "negative_length",
        "huge_length",
        "declared_overflow",
        "missing_query",
        "duplicate_query",
        "unknown_query",
        "query_overflow",
        "get_body",
        "delete_body",
        "post_query",
        "patch_query",
        "delete_query",
        "patch_month",
        "patch_currency",
        "patch_empty",
        "patch_null_amount",
    ],
)
@private_transaction_failures
def test_target_strict_http_limits_and_errors(
    monthly_target_setup: TargetSetup, case: str
) -> None:
    setup = monthly_target_setup
    method = "POST"
    key: UUID | None = None
    payload = data()
    raw: bytes | None = None
    query: Any = None
    status, code, message = (
        422,
        "validation_error",
        "Invalid monthly reference request.",
    )
    headers = list(
        auth_headers(setup.base.token_for(subject=setup.base.pair.a.subject)).items()
    )
    headers.append(("Content-Type", "application/json"))
    raw_cases = {
        "numeric": b'{"month":"2026-09","currency":"USD","target_amount":1}',
        "boolean": b'{"month":"2026-09","currency":"USD","target_amount":true}',
        "array": b"[]",
        "null": b"null",
        "nan": b'{"target_amount":NaN}',
        "infinity": b'{"target_amount":Infinity}',
        "exponent": b'{"target_amount":1e99}',
        "invalid_utf8": b"\xff{}",
        "deep": b"[" * 2000 + b"]" * 2000,
        "duplicate": (
            b'{"month":"2026-09","currency":"USD",'
            b'"target_amount":"1","target_amount":"2"}'
        ),
        "nested_duplicate": b'{"notes":{"extra":"first","extra":"second"}}',
        "empty": b"",
    }
    changes: dict[str, dict[str, Any]] = {
        "unknown": {"extra": "private"},
        "authority": {"ledger_id": str(setup.base.pair.b.ledger_id)},
        "bad_amount": {"target_amount": "fictional-invalid-amount"},
        "precision": {"target_amount": "1.00000"},
        "negative_zero": {"target_amount": "-0"},
        "leading_zero": {"target_amount": "01"},
        "spaces": {"target_amount": " 1 "},
        "too_large": {"target_amount": "1000000000000000"},
        "signed": {"target_amount": "+1"},
        "exponent_string": {"target_amount": "1e2"},
        "grouped": {"target_amount": "1,000"},
        "unicode_amount": {"target_amount": "１"},
        "nan_string": {"target_amount": "NaN"},
        "bad_month": {"month": "0000-13"},
        "zero_month": {"month": "2026-00"},
        "nonpadded_month": {"month": "2026-9"},
        "long_year": {"month": "10000-01"},
        "unicode_month": {"month": "２０２６-09"},
        "bad_currency": {"currency": "usd"},
        "unknown_currency": {"currency": "ZZZ"},
        "xts": {"currency": "XTS"},
        "xxx": {"currency": "XXX"},
        "long_notes": {"notes": "🪷" * 501},
        "control_notes": {"notes": "private\ncontrol"},
        "surrogate_notes": {"notes": "private\ud800note"},
        "numeric_notes": {"notes": 123},
    }
    if case in raw_cases:
        raw = raw_cases[case]
    elif case in changes:
        payload.update(changes[case])
    elif case == "missing":
        del payload["currency"]
    elif case in {
        "media",
        "missing_media",
        "charset",
        "encoding",
        "duplicate_media",
        "duplicate_encoding",
    }:
        status, code, message = 415, "unsupported_media_type", "JSON content required."
        if case in {"media", "charset"}:
            headers[-1] = (
                "Content-Type",
                "text/plain" if case == "media" else "application/json;charset=latin1",
            )
        elif case == "missing_media":
            headers.pop()
        elif case == "encoding":
            headers.append(("Content-Encoding", "gzip"))
        elif case == "duplicate_media":
            headers.append(("Content-Type", "application/json"))
        else:
            headers.extend([("Content-Encoding", "identity")] * 2)
    elif case in {
        "duplicate_length",
        "negative_length",
        "huge_length",
        "declared_overflow",
    }:
        lengths = {
            "duplicate_length": ["1", "1"],
            "negative_length": ["-1"],
            "huge_length": ["9" * 40],
            "declared_overflow": ["4097"],
        }
        headers.extend(("Content-Length", value) for value in lengths[case])
        if case == "declared_overflow":
            status, code, message = (
                413,
                "request_body_too_large",
                "Monthly reference request too large.",
            )
    elif case in {
        "missing_query",
        "duplicate_query",
        "unknown_query",
        "query_overflow",
        "get_body",
    }:
        method, raw = "GET", b""
        query = [("month", "2026-09"), ("currency", "USD")]
        if case == "missing_query":
            query.pop()
        elif case == "duplicate_query":
            query.append(("month", "2026-09"))
        elif case == "unknown_query":
            query.append(("unknown", "private"))
        elif case == "query_overflow":
            query.append(("unknown", "x" * 4096))
        else:
            raw = b" "
    else:
        method = (
            "DELETE"
            if case.startswith("delete")
            else "POST"
            if case == "post_query"
            else "PATCH"
        )
        if method != "POST":
            key = UUID(target_payload(mutate(setup, json=data()), status=201)["id"])
        payload = {"notes": "Fictional denied change"}
        if case.endswith("query"):
            query = {"extra": "private"}
        elif case == "patch_month":
            payload = {"month": "2026-09"}
        elif case == "patch_currency":
            payload = {"currency": "USD"}
        elif case == "patch_empty":
            payload = {}
        elif case == "patch_null_amount":
            payload = {"target_amount": None}
        if method == "DELETE":
            raw = b" " if case == "delete_body" else b""
    if raw is None:
        raw = json.dumps(payload, ensure_ascii=case == "surrogate_notes").encode()
    before = snapshot(setup)
    response = request_target(
        setup, method, key=key, headers=headers, params=query, content=raw
    )
    fixed_error(response, status, code, message)
    ensure(snapshot(setup) == before)


@pytest.mark.parametrize("method", ["POST", "PATCH"])
@pytest.mark.parametrize(
    "case",
    [
        "exact",
        "understated",
        "understated_over",
        "absent",
        "chunked",
        "one_over",
        "huge_chunk",
        "get",
        "delete",
    ],
)
@private_transaction_failures
def test_target_streamed_limit_and_early_stop(
    monthly_target_setup: TargetSetup,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    method: str,
) -> None:
    setup = monthly_target_setup
    key = (
        UUID(target_payload(mutate(setup, json=data()), status=201)["id"])
        if case == "delete" or (method == "PATCH" and case != "get")
        else None
    )
    raw = json.dumps(
        data() if method == "POST" else {"notes": "Fictional target note"}
    ).encode()
    exact = raw + b" " * (4096 - len(raw))
    chunks = [exact[:2048], exact[2048:]]
    if case in {"absent", "chunked", "one_over", "understated_over"}:
        chunks += [b"x", b"never consumed"]
    elif case == "huge_chunk":
        chunks = [b"x" * 4097, b"never consumed"]
    elif case in {"get", "delete"}:
        chunks = [b" ", b"never consumed"]
    received = [0]
    transport = setup.base.client._transport
    original = cast(Any, transport).app

    async def application(scope: Any, receive: Any, send: Any) -> None:
        scope = {
            **scope,
            "headers": [
                (name, value)
                for name, value in scope["headers"]
                if name.lower() != b"content-length"
            ],
        }
        if case in {"understated", "understated_over"}:
            scope["headers"].append((b"content-length", b"1"))
        if case == "chunked":
            scope["headers"].append((b"transfer-encoding", b"chunked"))

        async def receive_chunk() -> dict[str, Any]:
            index = received[0]
            received[0] += 1
            return {
                "type": "http.request",
                "body": chunks[index],
                "more_body": index < len(chunks) - 1,
            }

        await original(scope, receive_chunk, send)

    before = snapshot(setup)
    with monkeypatch.context() as patch:
        patch.setattr(transport, "app", application)
        if case in {"exact", "understated"}:
            response = mutate(
                setup,
                method,
                key=key,
                content=b"",
                headers={
                    **auth_headers(
                        setup.base.token_for(subject=setup.base.pair.a.subject)
                    ),
                    "Content-Type": "application/json; charset=utf-8",
                    "Content-Encoding": "identity",
                },
            )
        else:
            response = request_target(
                setup,
                "GET" if case == "get" else "DELETE" if case == "delete" else method,
                key=key,
                content=b"",
                headers={
                    **auth_headers(
                        setup.base.token_for(subject=setup.base.pair.a.subject)
                    ),
                    "Content-Type": "application/json",
                },
                params={"month": "2026-09", "currency": "USD"}
                if case == "get"
                else None,
            )
    if case in {"exact", "understated"}:
        target_payload(response, status=201 if method == "POST" else 200)
    else:
        empty_only = case in {"get", "delete"}
        fixed_error(
            response,
            422 if empty_only else 413,
            "validation_error" if empty_only else "request_body_too_large",
            "Invalid monthly reference request."
            if empty_only
            else "Monthly reference request too large.",
        )
        ensure(snapshot(setup) == before)
    ensure(
        received[0]
        == (
            2
            if case in {"exact", "understated"}
            else 1
            if case in {"huge_chunk", "get", "delete"}
            else 3
        )
    )


@private_transaction_failures
def test_target_exact_query_limit_and_calendar_edges(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    before = snapshot(setup)
    for month in ("0001-01", "9999-12"):
        query = "month=" + month + "&currency=USD"
        path = (
            target_path(setup.base.pair.a.ledger_id)
            + "?"
            + "&" * (4096 - len(query))
            + query
        )
        headers = auth_headers(setup.base.token_for(subject=setup.base.pair.a.subject))
        response = setup.base.client.get(path, headers=headers)
        successful(response)
        ensure(response.json() == {"month": month, "currency": "USD", "target": None})
        fixed_error(
            setup.base.client.get(path + "&", headers=headers),
            422,
            "validation_error",
            "Invalid monthly reference request.",
        )
    ensure(snapshot(setup) == before)


@pytest.mark.parametrize("case", ["disconnect", "cancel"])
@private_transaction_failures
def test_target_transport_control_flow_propagates(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from starlette.requests import Request

    http = import_module("app.monthly_targets.http")
    error = ClientDisconnect if case == "disconnect" else asyncio.CancelledError

    async def receive() -> dict[str, Any]:
        raise error()

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [(b"content-type", b"application/json")],
        },
        receive,
    )
    with pytest.raises(error):
        asyncio.run(http._read_body(request))

    async def interrupted(worker: Any) -> Any:
        raise error()

    monkeypatch.setattr(http_session, "run_in_threadpool", interrupted)
    with pytest.raises(error):
        asyncio.run(http._run(request, lambda session: b""))


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "case",
    ["audit", "availability", "unrelated_unique", "sql", "commit", "commit_available"],
)
@private_transaction_failures
def test_target_commit_and_audit_failure_has_no_success(
    monthly_target_setup: TargetSetup,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    case: str,
) -> None:
    setup = monthly_target_setup
    key = (
        UUID(target_payload(mutate(setup, json=data()), status=201)["id"])
        if method != "POST"
        else None
    )
    engine = resource_engine(setup)
    before = snapshot(setup)
    written, faulted = [False], [False]
    statuses: list[int] = []
    original_commit = engine.dialect.do_commit

    def after(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        statement_object = getattr(
            getattr(context, "compiled", None), "statement", None
        )
        table = getattr(statement_object, "table", None)
        if getattr(table, "name", None) == "monthly_targets" and (
            context.isinsert or context.isupdate or context.isdelete
        ):
            written[0] = True

    def audit_fault(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        statement_object = getattr(
            getattr(context, "compiled", None), "statement", None
        )
        table = getattr(statement_object, "table", None)
        if getattr(table, "name", None) != "audit_events" or case.startswith("commit"):
            return
        faulted[0] = True
        ensure(written[0])
        if case == "unrelated_unique":
            connection.execute(
                insert(User).values(
                    id=setup.base.pair.a.user_id,
                    auth_subject="fictional-target-unique-fault",
                )
            )
        elif case == "availability":
            connection.exec_driver_sql("SET LOCAL statement_timeout='5ms'")
            connection.exec_driver_sql("SELECT pg_sleep(1)")
        elif case == "sql":
            connection.exec_driver_sql("SELECT 1 / 0")
        raise RuntimeError("Fictional private target audit fault")

    def commit(driver: Any) -> None:
        if written[0]:
            faulted[0] = True
            if case == "commit_available":
                raise psycopg.errors.SerializationFailure(
                    "Fictional private commit failure"
                )
            raise RuntimeError("Fictional private target commit fault")
        original_commit(driver)

    transport = setup.base.client._transport
    original_app = cast(Any, transport).app

    async def application(scope: Any, receive: Any, send: Any) -> None:
        async def observed_send(message: Any) -> None:
            if message["type"] == "http.response.start":
                statuses.append(message["status"])
            await send(message)

        await original_app(scope, receive, observed_send)

    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "before_cursor_execute", audit_fault)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(transport, "app", application)
            if case.startswith("commit"):
                patch.setattr(engine.dialect, "do_commit", commit)
            if method == "POST":
                response = request_target(setup, method, key=key, json=data())
            elif method == "PATCH":
                response = request_target(
                    setup,
                    method,
                    key=key,
                    json={"notes": "Fictional rolled-back note"},
                )
            else:
                response = request_target(setup, method, key=key)
    finally:
        event.remove(engine, "after_cursor_execute", after)
        event.remove(engine, "before_cursor_execute", audit_fault)
    unavailable = case in {"availability", "commit_available"}
    status = 503 if unavailable else 500
    fixed_error(
        response,
        status,
        "monthly_target_unavailable" if unavailable else "internal_error",
        "Monthly reference operation unavailable."
        if unavailable
        else "Internal error.",
    )
    ensure(written[0] and faulted[0] and statuses == [status])
    ensure(snapshot(setup) == before)


@private_transaction_failures
def test_target_named_conflict_and_stored_state(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    key = UUID(target_payload(mutate(setup, json=data()), status=201)["id"])
    before = snapshot(setup)
    fixed_error(
        request_target(setup, "POST", json=data()),
        409,
        "monthly_target_conflict",
        "Monthly reference already exists.",
    )
    ensure(snapshot(setup) == before)
    with setup.base.engine.begin() as connection:
        connection.execute(
            text("UPDATE monthly_targets SET notes=:notes WHERE id=:id"),
            {"notes": "Fictional retained\ncontrol", "id": key},
        )
    before = snapshot(setup)
    for method in ("GET", "PATCH", "DELETE"):
        if method == "GET":
            response = request_target(
                setup,
                method,
                key=None,
                params={"month": "2026-09", "currency": "USD"},
            )
        elif method == "PATCH":
            response = request_target(setup, method, key=key, json={"notes": None})
        else:
            response = request_target(setup, method, key=key)
        fixed_error(
            response,
            409,
            "monthly_target_state_conflict",
            "Stored monthly reference requires correction.",
        )
        ensure(snapshot(setup) == before)


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
@private_transaction_failures
def test_target_success_waits_for_driver_commit_return(
    monthly_target_setup: TargetSetup, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    setup = monthly_target_setup
    key = (
        UUID(target_payload(mutate(setup, json=data()), status=201)["id"])
        if method in {"PATCH", "DELETE"}
        else None
    )
    engine = resource_engine(setup)
    entered, resume, returned = Event(), Event(), Event()
    resource_written = [False]
    starts: list[tuple[int, bool]] = []
    original_commit = engine.dialect.do_commit
    transport = setup.base.client._transport
    original_app = cast(Any, transport).app

    def written(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "monthly_targets" in statement:
            resource_written[0] = True

    def commit(driver: Any) -> None:
        if resource_written[0]:
            entered.set()
            if not resume.wait(5):
                raise RuntimeError("Target commit gate timed out")
        original_commit(driver)
        if resource_written[0]:
            returned.set()

    async def application(scope: Any, receive: Any, send: Any) -> None:
        async def observed_send(message: Any) -> None:
            if message["type"] == "http.response.start":
                starts.append((message["status"], returned.is_set()))
            await send(message)

        await original_app(scope, receive, observed_send)

    before = snapshot(setup)
    event.listen(engine, "after_cursor_execute", written)
    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
            patch.setattr(engine.dialect, "do_commit", commit)
            patch.setattr(transport, "app", application)
            if method == "GET":
                future = pool.submit(
                    request_target,
                    setup,
                    method,
                    key=key,
                    params={"month": "2026-09", "currency": "USD"},
                )
            elif method == "POST":
                future = pool.submit(mutate, setup, method, key=key, json=data())
            elif method == "PATCH":
                future = pool.submit(
                    mutate,
                    setup,
                    method,
                    key=key,
                    json={"notes": "Fictional committed note"},
                )
            else:
                future = pool.submit(mutate, setup, method, key=key)
            try:
                ensure(
                    entered.wait(4)
                    and not future.done()
                    and not starts
                    and not returned.is_set()
                )
                ensure(snapshot(setup) == before)
            finally:
                resume.set()
            response = future.result(timeout=15)
    finally:
        resume.set()
        event.remove(engine, "after_cursor_execute", written)
    successful(response, 201 if method == "POST" else 200)
    ensure(starts == [(201 if method == "POST" else 200, True)])
