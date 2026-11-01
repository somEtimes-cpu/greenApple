import json
import logging
import sys
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, ExitStack
from threading import Event
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import SigningKey
from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, event, insert, select, update
from sqlalchemy.orm import Session
from tenant_support import (
    Tenant,
    TenantScenario,
    assert_api_error,
    assert_exact_ids,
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
from app.auth.ledger import LedgerAccess, Role, require_minimum_role
from app.auth.ledger_http import require_ledger_role
from app.categories.defaults import DEFAULT_CATEGORIES
from app.main import create_app
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning.service import MeResponse

ScenarioFactory = Callable[[], AbstractContextManager[TenantScenario]]
ClientFactory = Callable[..., AbstractContextManager[TestClient]]
TokenFactory = Callable[..., str]


def _witness_rows(*, engine: Engine, access: LedgerAccess) -> list[dict[str, str]]:
    require_minimum_role(access=access, minimum_role="viewer")
    with Session(engine) as session:
        return [
            {"id": str(row.id), "ledger_id": str(row.ledger_id)}
            for row in session.execute(
                select(Category.id, Category.ledger_id).where(
                    Category.ledger_id == access.ledger_id
                )
            )
        ]


def _add_witness_probe(app: FastAPI) -> None:
    @app.get("/_test/ledgers/{ledger_id}/witness")
    def witness(
        response: Response,
        access: Annotated[LedgerAccess, Depends(require_ledger_role("viewer"))],
    ) -> list[dict[str, str]]:
        rows = _witness_rows(engine=app.state.provisioning_engine, access=access)
        response.headers["Cache-Control"] = "no-store"
        return rows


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
            "/api/v1/ledgers/{ledger_id}/merchants",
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
            "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/order",
            "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/process",
            "/api/v1/ledgers/{ledger_id}/evidence/files/{file_id}/download",
            "/api/v1/ledgers/{ledger_id}/proposals",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/reject",
            "/api/v1/ledgers/{ledger_id}/reports/monthly",
            "/api/v1/ledgers/{ledger_id}/reports/cash-flow",
            "/api/v1/ledgers/{ledger_id}/reports/personal-spending",
            "/api/v1/ledgers/{ledger_id}/reports/merchants",
            "/api/v1/ledgers/{ledger_id}/monthly-targets",
            "/api/v1/ledgers/{ledger_id}/monthly-targets/{target_id}",
        }
        assert set(paths["/api/v1/ledgers/{ledger_id}/categories"]) == {"get", "post"}
        assert set(paths["/api/v1/ledgers/{ledger_id}/payment-methods"]) == {
            "get",
            "post",
        }
        assert set(
            paths["/api/v1/ledgers/{ledger_id}/payment-methods/{payment_method_id}"]
        ) == {"patch", "delete"}
        assert set(paths["/api/v1/ledgers/{ledger_id}/categories/{category_id}"]) == {
            "patch",
            "delete",
        }
        assert not any("/_test/" in getattr(route, "path", "") for route in app.routes)
        assert app.dependency_overrides == {}
    assert ledger_http._get_ledger_access is original
    with tenant_client() as client:
        assert set(cast(FastAPI, client.app).openapi()["paths"]) == {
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
            "/api/v1/ledgers/{ledger_id}/merchants",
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
            "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/order",
            "/api/v1/ledgers/{ledger_id}/evidence/bundles/{bundle_id}/process",
            "/api/v1/ledgers/{ledger_id}/evidence/files/{file_id}/download",
            "/api/v1/ledgers/{ledger_id}/proposals",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept",
            "/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/reject",
            "/api/v1/ledgers/{ledger_id}/reports/monthly",
            "/api/v1/ledgers/{ledger_id}/reports/cash-flow",
            "/api/v1/ledgers/{ledger_id}/reports/personal-spending",
            "/api/v1/ledgers/{ledger_id}/reports/merchants",
            "/api/v1/ledgers/{ledger_id}/monthly-targets",
            "/api/v1/ledgers/{ledger_id}/monthly-targets/{target_id}",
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


def test_reservation_without_request_keeps_database_and_other_scenario_unchanged(
    tenant_scenario: ScenarioFactory,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        with tenant_scenario() as scenario:
            with scenario.reserve_personal_provisioning() as subject:
                with scenario.engine.connect() as observer:
                    assert (
                        observer.scalar(
                            select(User.id).where(User.auth_subject == subject)
                        )
                        is None
                    )
            scenario.cleanup()
        assert pair_rows(independent.engine, pair) == before


@pytest.mark.parametrize("request_failed", [False, True])
def test_reservation_captures_real_me_even_when_browser_request_fails(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    request_failed: bool,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        graph: MeResponse | None = None
        with tenant_scenario() as scenario, tenant_client() as client:

            def browser() -> None:
                nonlocal graph
                with scenario.reserve_personal_provisioning() as subject:
                    response = client.get(
                        "/api/v1/me",
                        headers=auth_headers(token_for(subject=subject)),
                    )
                    assert_valid_access(response, expected_status=200)
                    graph = MeResponse.model_validate_json(response.content)
                    if request_failed:
                        raise RuntimeError("Synthetic browser failure")

            if request_failed:
                with pytest.raises(RuntimeError, match="Synthetic browser failure"):
                    browser()
            else:
                browser()
            assert graph is not None
            scenario.commit_role_change(
                user_id=graph.user.id, ledger_id=graph.ledgers[0].id, role="owner"
            )
        with independent.engine.connect() as observer:
            assert (
                observer.scalar(select(User.id).where(User.id == graph.user.id)) is None
            )
            assert (
                observer.scalars(
                    select(Category.id).where(Category.ledger_id == graph.ledgers[0].id)
                ).all()
                == []
            )
        assert pair_rows(independent.engine, pair) == before


def test_reservation_rejects_ambiguous_graph_without_adopting_it(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        graph: MeResponse | None = None
        category_ids: list[UUID] = []
        with tenant_scenario() as scenario, tenant_client() as client:
            try:
                with pytest.raises(ValueError, match="Ambiguous"):
                    with scenario.reserve_personal_provisioning() as subject:
                        response = client.get(
                            "/api/v1/me",
                            headers=auth_headers(token_for(subject=subject)),
                        )
                        graph = MeResponse.model_validate_json(response.content)
                        with independent.engine.begin() as connection:
                            category_ids.extend(
                                connection.scalars(
                                    select(Category.id).where(
                                        Category.ledger_id == graph.ledgers[0].id
                                    )
                                )
                            )
                            connection.execute(
                                insert(LedgerMembership).values(
                                    user_id=graph.user.id,
                                    ledger_id=pair.a.ledger_id,
                                    role="viewer",
                                )
                            )
                assert graph is not None
                scenario.cleanup()
                with independent.engine.connect() as observer:
                    assert (
                        observer.scalar(select(User.id).where(User.id == graph.user.id))
                        == graph.user.id
                    )
                assert pair_rows(independent.engine, pair) == before
            finally:
                if graph is not None:
                    with independent.engine.begin() as connection:
                        connection.execute(
                            delete(LedgerMembership).where(
                                LedgerMembership.user_id == graph.user.id,
                                LedgerMembership.ledger_id == pair.a.ledger_id,
                            )
                        )
                        connection.execute(
                            delete(Category).where(Category.id.in_(category_ids))
                        )
                        connection.execute(
                            delete(LedgerMembership).where(
                                LedgerMembership.user_id == graph.user.id,
                                LedgerMembership.ledger_id == graph.ledgers[0].id,
                            )
                        )
                        connection.execute(
                            delete(Ledger).where(Ledger.id == graph.ledgers[0].id)
                        )
                        connection.execute(delete(User).where(User.id == graph.user.id))
        assert pair_rows(independent.engine, pair) == before


def test_me_setup_uses_real_provisioning_and_exact_cleanup(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        with tenant_scenario() as scenario, tenant_client() as client:
            responses: list[MeResponse] = []
            original = client.get

            def observed(*args: Any, **kwargs: Any) -> Any:
                response = original(*args, **kwargs)
                assert_valid_access(response, expected_status=200)
                assert response.headers["cache-control"] == "no-store"
                responses.append(MeResponse.model_validate_json(response.content))
                return response

            with monkeypatch.context() as patch:
                patch.setattr(client, "get", observed)
                actor = scenario.commit_personal_via_me(client, token_for=token_for)
            assert len(responses) == 1
            assert responses[0].user.id == actor.user_id
            assert len(responses[0].ledgers) == 1
            assert responses[0].ledgers[0].id == actor.ledger_id
            with independent.engine.connect() as observer:
                assert observer.scalars(
                    select(User.id).where(User.auth_subject == actor.subject)
                ).all() == [actor.user_id]
                assert observer.execute(
                    select(Ledger.name, Ledger.timezone, Ledger.base_currency).where(
                        Ledger.id == actor.ledger_id
                    )
                ).one() == ("Personal", "America/Chicago", "USD")
                assert [
                    tuple(row)
                    for row in observer.execute(
                        select(LedgerMembership.ledger_id, LedgerMembership.role).where(
                            LedgerMembership.user_id == actor.user_id
                        )
                    )
                ] == [(actor.ledger_id, "owner")]
                categories = observer.execute(
                    select(
                        Category.id,
                        Category.name,
                        Category.direction_scope,
                        Category.is_system,
                        Category.sort_order,
                        Category.is_active,
                        Category.created_at,
                    ).where(Category.ledger_id == actor.ledger_id)
                ).all()
                category_ids = [row.id for row in categories]
                assert len(categories) == 21
                assert {tuple(row[1:5]) for row in categories} == set(
                    DEFAULT_CATEGORIES
                )
                assert all(
                    row.is_active and row.created_at.tzinfo for row in categories
                )
        with independent.engine.connect() as observer:
            assert (
                observer.scalar(select(User.id).where(User.id == actor.user_id)) is None
            )
            assert (
                observer.scalar(select(Ledger.id).where(Ledger.id == actor.ledger_id))
                is None
            )
            assert (
                observer.scalars(
                    select(Category.id).where(Category.id.in_(category_ids))
                ).all()
                == []
            )
            assert (
                observer.scalars(
                    select(LedgerMembership.user_id).where(
                        LedgerMembership.user_id == actor.user_id
                    )
                ).all()
                == []
            )
        assert pair_rows(independent.engine, pair) == before


def test_me_setup_captures_rows_after_response_loss(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        responses: list[MeResponse] = []
        with tenant_scenario() as scenario, tenant_client() as client:
            original = client.get

            def lose_response(*args: Any, **kwargs: Any) -> Any:
                response = original(*args, **kwargs)
                assert_valid_access(response, expected_status=200)
                responses.append(MeResponse.model_validate_json(response.content))
                raise RuntimeError("Synthetic response loss")

            with monkeypatch.context() as patch:
                patch.setattr(client, "get", lose_response)
                with pytest.raises(RuntimeError, match="Synthetic response loss"):
                    scenario.commit_personal_via_me(client, token_for=token_for)
            assert len(responses) == 1
            graph = responses[0]
            with independent.engine.connect() as observer:
                assert (
                    observer.scalar(select(User.id).where(User.id == graph.user.id))
                    == graph.user.id
                )
                assert (
                    observer.scalar(
                        select(Ledger.id).where(Ledger.id == graph.ledgers[0].id)
                    )
                    == graph.ledgers[0].id
                )
        with independent.engine.connect() as observer:
            assert (
                observer.scalar(select(User.id).where(User.id == graph.user.id)) is None
            )
            assert (
                observer.scalar(
                    select(Ledger.id).where(Ledger.id == graph.ledgers[0].id)
                )
                is None
            )
            assert (
                observer.scalars(
                    select(Category.id).where(Category.ledger_id == graph.ledgers[0].id)
                ).all()
                == []
            )
        assert pair_rows(independent.engine, pair) == before


@pytest.mark.parametrize("malformation", ["uuid", "json", "extra-field"])
@pytest.mark.parametrize("observation_failed", [False, True])
def test_me_validation_failure_is_sanitized_and_owned_rows_are_cleaned(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
    malformation: str,
    observation_failed: bool,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        graphs: list[MeResponse] = []
        with tenant_scenario() as scenario, tenant_client() as client:
            original_get = client.get
            original_capture = scenario._capture_reserved

            def malformed_response(*args: Any, **kwargs: Any) -> httpx.Response:
                response = original_get(*args, **kwargs)
                assert_valid_access(response, expected_status=200)
                assert response.headers["cache-control"] == "no-store"
                graph = MeResponse.model_validate_json(response.content)
                graphs.append(graph)
                body = response.json()
                if malformation == "uuid":
                    body["user"]["id"] = str(graph.user.id) + "!"
                elif malformation == "extra-field":
                    body["private"] = str(graph.user.id)
                else:
                    return httpx.Response(
                        200,
                        content=(
                            '{"private":"' + str(graph.user.id) + '",invalid'
                        ).encode(),
                        headers={"Cache-Control": "no-store"},
                    )
                return httpx.Response(
                    200, json=body, headers={"Cache-Control": "no-store"}
                )

            def fail_after_capture(subject: str) -> Tenant | None:
                original_capture(subject)
                raise RuntimeError("private-reconciliation-sentinel")

            with monkeypatch.context() as patch:
                patch.setattr(client, "get", malformed_response)
                if observation_failed:
                    patch.setattr(scenario, "_capture_reserved", fail_after_capture)
                with pytest.raises(Exception) as failure:
                    scenario.commit_personal_via_me(client, token_for=token_for)
            assert len(graphs) == 1
            graph = graphs[0]
            rendered = "".join(traceback.format_exception(failure.value))
            assert str(graph.user.id) not in rendered
            assert "private-reconciliation-sentinel" not in rendered
            assert isinstance(failure.value, AssertionError)
            assert failure.value.__cause__ is None
            assert failure.value.__context__ is None
            with independent.engine.connect() as observer:
                assert (
                    observer.scalar(select(User.id).where(User.id == graph.user.id))
                    == graph.user.id
                )
        with independent.engine.connect() as observer:
            assert (
                observer.scalar(select(User.id).where(User.id == graph.user.id)) is None
            )
            assert (
                observer.scalar(
                    select(Ledger.id).where(Ledger.id == graph.ledgers[0].id)
                )
                is None
            )
            assert (
                observer.scalars(
                    select(Category.id).where(Category.ledger_id == graph.ledgers[0].id)
                ).all()
                == []
            )
        assert pair_rows(independent.engine, pair) == before


def test_me_setup_does_not_guess_on_ambiguous_state(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tenant_scenario() as independent:
        pair = independent.commit_pair()
        before = pair_rows(independent.engine, pair)
        responses: list[MeResponse] = []
        category_ids: list[Any] = []
        with tenant_scenario() as scenario, tenant_client() as client:
            original = client.get

            def make_ambiguous(*args: Any, **kwargs: Any) -> Any:
                response = original(*args, **kwargs)
                assert_valid_access(response, expected_status=200)
                graph = MeResponse.model_validate_json(response.content)
                responses.append(graph)
                with independent.engine.begin() as connection:
                    category_ids.extend(
                        connection.scalars(
                            select(Category.id).where(
                                Category.ledger_id == graph.ledgers[0].id
                            )
                        ).all()
                    )
                    connection.execute(
                        insert(LedgerMembership).values(
                            user_id=graph.user.id,
                            ledger_id=pair.a.ledger_id,
                            role="viewer",
                        )
                    )
                return response

            try:
                with monkeypatch.context() as patch:
                    patch.setattr(client, "get", make_ambiguous)
                    with pytest.raises(ValueError, match="Ambiguous"):
                        scenario.commit_personal_via_me(client, token_for=token_for)
                assert len(responses) == 1
                graph = responses[0]
                scenario.cleanup()
                with independent.engine.connect() as observer:
                    assert (
                        observer.scalar(select(User.id).where(User.id == graph.user.id))
                        == graph.user.id
                    )
                    assert (
                        observer.scalar(
                            select(Ledger.id).where(Ledger.id == graph.ledgers[0].id)
                        )
                        == graph.ledgers[0].id
                    )
                    assert (
                        observer.scalar(
                            select(Ledger.id).where(Ledger.id == pair.a.ledger_id)
                        )
                        == pair.a.ledger_id
                    )
            finally:
                if responses:
                    graph = responses[0]
                    with independent.engine.begin() as connection:
                        connection.execute(
                            delete(LedgerMembership).where(
                                LedgerMembership.user_id == graph.user.id,
                                LedgerMembership.ledger_id == pair.a.ledger_id,
                            )
                        )
                        connection.execute(
                            delete(Category).where(Category.id.in_(category_ids))
                        )
                        connection.execute(
                            delete(LedgerMembership).where(
                                LedgerMembership.user_id == graph.user.id,
                                LedgerMembership.ledger_id == graph.ledgers[0].id,
                            )
                        )
                        connection.execute(
                            delete(Ledger).where(Ledger.id == graph.ledgers[0].id)
                        )
                        connection.execute(delete(User).where(User.id == graph.user.id))
        assert pair_rows(independent.engine, pair) == before


def test_me_setup_rejects_wrong_database_and_reserved_subject_collision(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tenant_scenario() as scenario, tenant_client() as client:
        pair = scenario.commit_pair()
        before = pair_rows(scenario.engine, pair)

        def forbidden_request(*args: Any, **kwargs: Any) -> Any:
            pytest.fail("Precondition failure must not send HTTP")

        with monkeypatch.context() as patch:
            patch.setattr(client, "get", forbidden_request)
            foreign_engine = create_engine(
                scenario.engine.url.set(database="pei_other_test")
            )
            try:
                foreign = TenantScenario(foreign_engine)
                with pytest.raises(ValueError, match="same database"):
                    foreign.commit_personal_via_me(client, token_for=token_for)
            finally:
                foreign_engine.dispose()
            patch.setattr(scenario, "_new_subject", lambda label: pair.a.subject)
            with pytest.raises(ValueError, match="already exists"):
                scenario.commit_personal_via_me(client, token_for=token_for)
        assert pair_rows(scenario.engine, pair) == before


def test_revocation_and_role_changes_use_same_token(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as independent, tenant_scenario() as scenario:
        unrelated = independent.commit_pair(shared_roles=("viewer", "editor"))
        before = pair_rows(independent.engine, unrelated)
        pair = scenario.commit_pair(shared_roles=("owner", "editor"))
        assert pair.shared_ledger_id is not None
        headers = auth_headers(token_for(subject=pair.a.subject))
        with tenant_client(attach_routes=add_ledger_probes) as client:
            personal = ledger_path(pair.a.ledger_id, "viewer", prefix="/_test/ledgers")
            assert_valid_access(
                client.get(personal, headers=headers), expected_status=200
            )
            scenario.commit_membership_removal(
                user_id=pair.a.user_id, ledger_id=pair.a.ledger_id
            )
            assert_private_not_found(client.get(personal, headers=headers))
            for role, elevated_status in (
                ("owner", 200),
                ("viewer", 403),
                ("editor", 200),
                ("owner", 200),
            ):
                scenario.commit_role_change(
                    user_id=pair.a.user_id,
                    ledger_id=pair.shared_ledger_id,
                    role=cast(Role, role),
                )
                read = client.get(
                    ledger_path(
                        pair.shared_ledger_id, "viewer", prefix="/_test/ledgers"
                    ),
                    headers=headers,
                )
                assert_valid_access(read, expected_status=200)
                assert read.json()["role"] == role
                elevated = client.get(
                    ledger_path(
                        pair.shared_ledger_id, "editor", prefix="/_test/ledgers"
                    ),
                    headers=headers,
                )
                if elevated_status == 403:
                    assert_insufficient_role(elevated)
                else:
                    assert_valid_access(elevated, expected_status=200)
                for ledger_id, minimum, expected_role in (
                    (pair.b.ledger_id, "owner", "owner"),
                    (pair.shared_ledger_id, "editor", "editor"),
                ):
                    other = client.get(
                        ledger_path(ledger_id, minimum, prefix="/_test/ledgers"),
                        headers=auth_headers(token_for(subject=pair.b.subject)),
                    )
                    assert_valid_access(other, expected_status=200)
                    assert other.json()["role"] == expected_role
        assert pair_rows(independent.engine, unrelated) == before


def test_two_client_instances_have_independent_state(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with tenant_scenario() as scenario, ExitStack() as stack:
        pair = scenario.commit_pair()
        clients = [
            stack.enter_context(tenant_client(attach_routes=add_ledger_probes))
            for _ in range(2)
        ]
        apps = [cast(FastAPI, client.app) for client in clients]
        assert (
            apps[0].state.provisioning_engine is not apps[1].state.provisioning_engine
        )
        assert apps[0].state.identity_verifier is not apps[1].state.identity_verifier
        headers = auth_headers(token_for(subject=pair.a.subject))
        path = ledger_path(pair.a.ledger_id, "editor", prefix="/_test/ledgers")
        for client in clients:
            assert_valid_access(client.get(path, headers=headers), expected_status=200)
        scenario.commit_role_change(
            user_id=pair.a.user_id, ledger_id=pair.a.ledger_id, role="viewer"
        )
        for client in clients:
            assert_insufficient_role(client.get(path, headers=headers))
            assert_valid_access(
                client.get(
                    ledger_path(pair.a.ledger_id, "viewer", prefix="/_test/ledgers"),
                    headers=headers,
                ),
                expected_status=200,
            )


def test_uncommitted_change_is_not_committed_visibility(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
) -> None:
    with (
        tenant_scenario() as scenario,
        tenant_client(attach_routes=add_ledger_probes) as client,
    ):
        pair = scenario.commit_pair()
        headers = auth_headers(token_for(subject=pair.a.subject))
        path = ledger_path(pair.a.ledger_id, "editor", prefix="/_test/ledgers")
        staged, release = Event(), Event()

        def change_role() -> None:
            with scenario.engine.begin() as connection:
                changed = connection.execute(
                    update(LedgerMembership)
                    .where(
                        LedgerMembership.user_id == pair.a.user_id,
                        LedgerMembership.ledger_id == pair.a.ledger_id,
                    )
                    .values(role="viewer")
                )
                assert changed.rowcount == 1
                staged.set()
                assert release.wait(15), "Worker release gate timed out"

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(change_role)
            try:
                assert staged.wait(15), "Worker staging gate timed out"
                with scenario.engine.connect() as observer:
                    assert (
                        observer.scalar(
                            select(LedgerMembership.role).where(
                                LedgerMembership.user_id == pair.a.user_id,
                                LedgerMembership.ledger_id == pair.a.ledger_id,
                            )
                        )
                        == "owner"
                    )
                assert_valid_access(
                    client.get(path, headers=headers), expected_status=200
                )
                release.set()
                future.result(timeout=15)
                assert_insufficient_role(client.get(path, headers=headers))
                with scenario.engine.connect() as observer:
                    assert (
                        observer.scalar(
                            select(LedgerMembership.role).where(
                                LedgerMembership.user_id == pair.a.user_id,
                                LedgerMembership.ledger_id == pair.a.ledger_id,
                            )
                        )
                        == "viewer"
                    )
            finally:
                release.set()
                future.result(timeout=15)


def test_scope_assertions_detect_missing_ledger_predicate(
    tenant_scenario: ScenarioFactory,
    tenant_client: ClientFactory,
    token_for: TokenFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tenant_scenario() as scenario:
        pair = scenario.commit_pair()
        with scenario.engine.begin() as connection:
            a_id = scenario.insert_category(
                connection,
                ledger_id=pair.a.ledger_id,
                name="Same witness",
                direction_scope="both",
            )
            b_id = scenario.insert_category(
                connection,
                ledger_id=pair.b.ledger_id,
                name="Same witness",
                direction_scope="both",
            )
        with tenant_client(attach_routes=_add_witness_probe) as client:
            for actor, own_id, foreign in ((pair.a, a_id, b_id), (pair.b, b_id, a_id)):
                response = client.get(
                    ledger_path(actor.ledger_id, "witness", prefix="/_test/ledgers"),
                    headers=auth_headers(token_for(subject=actor.subject)),
                )
                assert_valid_access(response, expected_status=200)
                assert response.headers["cache-control"] == "no-store"
                assert_exact_ids(
                    [row["id"] for row in response.json()], expected=[own_id]
                )
                assert_no_foreign_ids(response.json(), forbidden=[foreign])

            def unscoped(
                *, engine: Engine, access: LedgerAccess
            ) -> list[dict[str, str]]:
                require_minimum_role(access=access, minimum_role="viewer")
                with Session(engine) as session:
                    return [
                        {"id": str(row.id), "ledger_id": str(row.ledger_id)}
                        for row in session.execute(
                            select(Category.id, Category.ledger_id)
                        )
                    ]

            path = ledger_path(pair.a.ledger_id, "witness", prefix="/_test/ledgers")
            headers = auth_headers(token_for(subject=pair.a.subject))
            with monkeypatch.context() as patch:
                patch.setattr(sys.modules[__name__], "_witness_rows", unscoped)
                leaked = client.get(path, headers=headers)
                assert_valid_access(leaked, expected_status=200)
                assert str(b_id) in [row["id"] for row in leaked.json()]
                with pytest.raises(
                    AssertionError, match="ID set or cardinality mismatch"
                ):
                    assert_exact_ids(
                        [row["id"] for row in leaked.json()], expected=[a_id]
                    )
                with pytest.raises(AssertionError, match="Forbidden scalar ID"):
                    assert_no_foreign_ids(
                        leaked.json(), forbidden=[b_id, pair.b.ledger_id]
                    )
            restored = client.get(path, headers=headers)
            assert_valid_access(restored, expected_status=200)
            assert_exact_ids([row["id"] for row in restored.json()], expected=[a_id])
            assert_no_foreign_ids(restored.json(), forbidden=[b_id, pair.b.ledger_id])
