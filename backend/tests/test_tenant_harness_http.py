import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, cast
from uuid import uuid4

import pytest
from conftest import SigningKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from tenant_support import (
    TenantScenario,
    assert_api_error,
    assert_insufficient_role,
    assert_no_foreign_ids,
    assert_no_private_values,
    assert_private_not_found,
    assert_same_private_not_found,
    assert_valid_access,
    auth_headers,
    ledger_path,
    verify_token,
)
from test_ledger_access_http import add_ledger_probes
from test_tenant_harness_postgres import pair_rows

from app.auth import ledger_http
from app.auth.identity import AuthenticationError
from app.auth.ledger import Role
from app.main import create_app
from app.models import User

ScenarioFactory = Callable[[], AbstractContextManager[TenantScenario]]
ClientFactory = Callable[..., AbstractContextManager[TestClient]]
TokenFactory = Callable[..., str]


def test_signed_ab_matrix_and_colliding_metadata(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        with tenant_client(attach_routes=add_ledger_probes) as client:
            for actor, foreign in ((pair.a, pair.b), (pair.b, pair.a)):
                headers = auth_headers(
                    token_for(
                        subject=actor.subject,
                        email="same@example.invalid",
                        display_name="Same",
                    )
                )
                response = client.get(
                    ledger_path(actor.ledger_id, "owner", prefix="/_test/ledgers"),
                    headers=headers,
                )
                assert_valid_access(response, expected_status=200)
                assert response.headers["cache-control"] == "no-store"
                assert response.json() == {
                    "user_id": str(actor.user_id),
                    "ledger_id": str(actor.ledger_id),
                    "role": "owner",
                }
                assert_no_foreign_ids(
                    response.json(), forbidden=[foreign.user_id, foreign.ledger_id]
                )
                denied = client.get(
                    ledger_path(foreign.ledger_id, "viewer", prefix="/_test/ledgers"),
                    headers=headers,
                )
                missing = client.get(
                    ledger_path(uuid4(), "viewer", prefix="/_test/ledgers"),
                    headers=headers,
                )
                assert_same_private_not_found(denied, missing)


@pytest.mark.parametrize(
    "stored,minimum,status",
    [
        ("viewer", "viewer", 200),
        ("viewer", "editor", 403),
        ("viewer", "owner", 403),
        ("editor", "viewer", 200),
        ("editor", "editor", 200),
        ("editor", "owner", 403),
        ("owner", "viewer", 200),
        ("owner", "editor", 200),
        ("owner", "owner", 200),
    ],
)
def test_literal_role_matrix_and_shared_scope(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    stored: Role,
    minimum: str,
    status: int,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair(shared_roles=("viewer", "editor"))
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=pair.a.ledger_id, role=stored
        )
        with tenant_client(attach_routes=add_ledger_probes) as client:
            token = token_for(subject=pair.a.subject)
            response = client.get(
                ledger_path(pair.a.ledger_id, minimum, prefix="/_test/ledgers"),
                headers=auth_headers(token),
            )
            if status == 200:
                assert_valid_access(response, expected_status=200)
                assert response.headers["cache-control"] == "no-store"
                assert response.json() == {
                    "user_id": str(pair.a.user_id),
                    "ledger_id": str(pair.a.ledger_id),
                    "role": stored,
                }
            else:
                assert_insufficient_role(response)
            for actor, role, allowed in (
                (pair.a, "viewer", (200, 403, 403)),
                (pair.b, "editor", (200, 200, 403)),
            ):
                headers = auth_headers(token_for(subject=actor.subject))
                assert pair.shared_ledger_id is not None
                for required, expected in zip(
                    ("viewer", "editor", "owner"), allowed, strict=True
                ):
                    response = client.get(
                        ledger_path(
                            pair.shared_ledger_id, required, prefix="/_test/ledgers"
                        ),
                        headers=headers,
                    )
                    if expected == 200:
                        assert_valid_access(response, expected_status=200)
                        assert response.headers["cache-control"] == "no-store"
                        assert response.json() == {
                            "user_id": str(actor.user_id),
                            "ledger_id": str(pair.shared_ledger_id),
                            "role": role,
                        }
                    else:
                        assert_insufficient_role(response)
                    foreign = pair.b if actor is pair.a else pair.a
                    assert_private_not_found(
                        client.get(
                            ledger_path(
                                foreign.ledger_id, required, prefix="/_test/ledgers"
                            ),
                            headers=headers,
                        )
                    )


def test_unknown_verified_subject_is_not_provisioned(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        subject = "unknown-synthetic-" + str(uuid4())
        before = pair_rows(scenario.engine, pair)
        with tenant_client(attach_routes=add_ledger_probes) as client:
            dml: list[bool] = []

            def sql(connection: Any, cursor: Any, statement: str, *args: Any) -> None:
                if (
                    statement.lstrip()
                    .upper()
                    .startswith(("INSERT", "UPDATE", "DELETE"))
                ):
                    dml.append(True)

            engine = cast(FastAPI, client.app).state.provisioning_engine
            event.listen(engine, "before_cursor_execute", sql)
            try:
                response = client.get(
                    ledger_path(pair.a.ledger_id, "owner", prefix="/_test/ledgers"),
                    headers=auth_headers(
                        token_for(
                            subject=subject,
                            email="same@example.invalid",
                            display_name="Same",
                        )
                    ),
                )
                assert_private_not_found(response)
                assert dml == []
            finally:
                event.remove(engine, "before_cursor_execute", sql)
        with scenario.engine.connect() as connection:
            assert (
                connection.scalar(select(User.id).where(User.auth_subject == subject))
                is None
            )
        assert pair_rows(scenario.engine, pair) == before


def test_auth_and_malformed_target_precede_checkout(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        headers = auth_headers(token_for(subject=pair.a.subject))
        with tenant_client(attach_routes=add_ledger_probes) as client:
            checkouts: list[bool] = []

            def checkout(*args: Any) -> None:
                checkouts.append(True)

            engine = cast(FastAPI, client.app).state.provisioning_engine
            event.listen(engine, "checkout", checkout)
            try:
                for raw, status, code, challenge in [
                    ({}, 401, "authentication_required", "Bearer"),
                    (
                        {"Authorization": "Bearer a.b.c"},
                        401,
                        "invalid_token",
                        'Bearer error="invalid_token"',
                    ),
                    (
                        [("Authorization", headers["Authorization"])] * 2,
                        400,
                        "invalid_request",
                        'Bearer error="invalid_request"',
                    ),
                    (
                        {"Authorization": "Bearer a b"},
                        400,
                        "invalid_request",
                        'Bearer error="invalid_request"',
                    ),
                ]:
                    response = client.get(
                        "/_test/ledgers/malformed/viewer", headers=raw
                    )
                    assert_api_error(
                        response,
                        status=status,
                        code=code,
                        message="Authentication required or invalid.",
                        challenge=challenge,
                    )
                for target in (
                    "malformed",
                    "x' OR 1=1 --",
                    " " + str(pair.a.ledger_id),
                    pair.a.ledger_id.hex,
                    "{" + str(pair.a.ledger_id) + "}",
                ):
                    assert_private_not_found(
                        client.get(
                            ledger_path(target, "viewer", prefix="/_test/ledgers"),
                            headers=headers,
                        )
                    )
                assert checkouts == []
                response = client.get(
                    ledger_path(
                        str(pair.a.ledger_id).upper(), "viewer", prefix="/_test/ledgers"
                    ),
                    headers=headers,
                )
                assert_valid_access(response, expected_status=200)
                assert response.json()["ledger_id"] == str(pair.a.ledger_id)
                assert len(checkouts) == 1
            finally:
                event.remove(engine, "checkout", checkout)


def test_client_identity_hints_do_not_select_membership(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        token = signing_keys[0].token(
            {
                **claims,
                "sub": pair.a.subject,
                "email": "same@example.invalid",
                "user_metadata": {
                    "user_id": str(pair.b.user_id),
                    "ledger_id": str(pair.b.ledger_id),
                    "role": "owner",
                    "full_name": "Same",
                },
            }
        )
        headers = {
            **auth_headers(token),
            "X-User-ID": str(pair.b.user_id),
            "X-Role": "owner",
            "X-Ledger-ID": str(pair.b.ledger_id),
        }
        with tenant_client(attach_routes=add_ledger_probes) as client:
            for target, status in ((pair.a.ledger_id, 200), (pair.b.ledger_id, 404)):
                response = client.request(
                    "GET",
                    ledger_path(target, "viewer", prefix="/_test/ledgers"),
                    headers=headers,
                    params={
                        "user_id": str(pair.b.user_id),
                        "role": "owner",
                        "ledger_id": str(pair.b.ledger_id),
                    },
                    json={
                        "user_id": str(pair.b.user_id),
                        "ledger_id": str(pair.b.ledger_id),
                        "role": "owner",
                    },
                )
                if status == 200:
                    assert_valid_access(response, expected_status=200)
                    assert response.json() == {
                        "user_id": str(pair.a.user_id),
                        "ledger_id": str(pair.a.ledger_id),
                        "role": "owner",
                    }
                else:
                    assert_private_not_found(response)


def test_probe_routes_are_instance_local(tenant_client: ClientFactory) -> None:
    original = ledger_http._get_ledger_access
    before = create_app()
    with tenant_client(attach_routes=add_ledger_probes) as client:
        probe = cast(FastAPI, client.app)
        assert "/_test/ledgers/{ledger_id}/owner" in probe.openapi()["paths"]
        assert probe.dependency_overrides == {}
    for app in (before, create_app()):
        assert set(app.openapi()["paths"]) == {"/api/v1/me", "/health/live"}
        assert not any("/_test/" in getattr(route, "path", "") for route in app.routes)
        assert app.dependency_overrides == {}
    assert ledger_http._get_ledger_access is original
    with tenant_client() as client:
        assert set(cast(FastAPI, client.app).openapi()["paths"]) == {
            "/api/v1/me",
            "/health/live",
        }


def test_requests_do_not_write_provisioning_or_leak_diagnostics(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        token = token_for(
            subject=pair.a.subject,
            email="profile-sentinel@example.invalid",
            display_name="private-profile",
        )
        before = pair_rows(scenario.engine, pair)
        queries: list[bool] = []
        dml: list[bool] = []

        def sql(connection: Any, cursor: Any, statement: str, *args: Any) -> None:
            if "JOIN ledger_memberships" in statement:
                queries.append(True)
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                dml.append(True)

        with tenant_client(attach_routes=add_ledger_probes) as client:
            engine = cast(FastAPI, client.app).state.provisioning_engine
            event.listen(engine, "before_cursor_execute", sql)
            try:
                with caplog.at_level(logging.WARNING, logger=ledger_http.__name__):
                    allowed = client.get(
                        ledger_path(pair.a.ledger_id, "owner", prefix="/_test/ledgers"),
                        headers=auth_headers(token),
                    )
                    assert_valid_access(allowed, expected_status=200)
                    denied = client.get(
                        ledger_path(
                            pair.b.ledger_id, "viewer", prefix="/_test/ledgers"
                        ),
                        headers={
                            **auth_headers(token),
                            "X-Request-ID": "private-request",
                        },
                        params={"secret": "private-query"},
                    )
                    assert_private_not_found(denied)
                assert len(queries) == 2 and dml == []
                wrong_key = signing_keys[1].token(
                    {**claims, "sub": pair.a.subject}, kid=signing_keys[0].kid
                )
                response = client.get(
                    ledger_path(pair.a.ledger_id, "owner", prefix="/_test/ledgers"),
                    headers=auth_headers(wrong_key),
                )
                assert_api_error(
                    response,
                    status=401,
                    code="invalid_token",
                    message="Authentication required or invalid.",
                    challenge='Bearer error="invalid_token"',
                )
                assert len(queries) == 2
            finally:
                event.remove(engine, "before_cursor_execute", sql)
            forbidden = [
                token,
                pair.a.subject,
                pair.b.subject,
                str(pair.a.user_id),
                str(pair.b.user_id),
                str(pair.a.ledger_id),
                str(pair.b.ledger_id),
                "private-profile",
                "profile-sentinel",
                "private-request",
                "private-query",
                "SELECT",
                "postgresql",
            ]
            assert_no_private_values(denied, forbidden=forbidden)
            for value in forbidden:
                assert value not in caplog.text
            diagnostics = [
                json.loads(record.message)
                for record in caplog.records
                if record.name == ledger_http.__name__
            ]
            assert len(diagnostics) == 1 and diagnostics[0]["outcome"] == "not_found"
        assert pair_rows(scenario.engine, pair) == before


def test_verify_token_returns_real_identity_without_db_write(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as scenario:
        subject = "unknown-direct-" + str(uuid4())
        token = token_for(subject=subject)
        with tenant_client() as client:
            identity = verify_token(client, token=token)
            assert (
                identity.subject == subject
                and identity.issuer == "https://auth.example.invalid/auth/v1"
            )
            with pytest.raises(AuthenticationError):
                verify_token(client, token="a.b.c")
        with scenario.engine.connect() as connection:
            assert (
                connection.scalar(select(User.id).where(User.auth_subject == subject))
                is None
            )
