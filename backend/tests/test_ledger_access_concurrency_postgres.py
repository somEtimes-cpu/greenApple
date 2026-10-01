import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from conftest import SigningKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, delete, insert, select, update
from sqlalchemy.exc import DBAPIError
from test_ledger_access_http import NOT_FOUND, probe_app
from test_ledger_access_postgres import member, snapshot

from app.auth import ledger_http
from app.auth.ledger import LedgerAccess, require_ledger_access
from app.auth.settings import AuthSettings
from app.models import LedgerMembership
from app.provisioning.settings import ProvisioningSettings


@pytest.fixture
def two_ledger_apps(
    auth_settings: AuthSettings,
    provisioning_settings: ProvisioningSettings,
    provisioning_engine: Engine,
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    owned_rows: tuple[list[str], list[UUID]],
) -> Iterator[tuple[list[TestClient], dict[str, str], UUID, UUID]]:
    subject, user_id, ledger_id = member(provisioning_engine, owned_rows)
    claims["sub"] = subject
    token = signing_keys[0].token(claims)
    with ExitStack() as stack:
        clients = [
            stack.enter_context(
                TestClient(
                    probe_app(auth_settings, signing_keys, provisioning_settings)
                )
            )
            for _ in range(2)
        ]
        for client in clients:
            assert client.portal is not None
            client.portal.call(
                cast(FastAPI, client.app).state.identity_verifier.verify, token
            )
        yield clients, {"Authorization": "Bearer " + token}, user_id, ledger_id


def hold_authorized(
    monkeypatch: pytest.MonkeyPatch, subject: str
) -> tuple[threading.Event, threading.Event]:
    entered, release = threading.Event(), threading.Event()
    claim = threading.Lock()
    first = True
    original = require_ledger_access

    def authorize(**kwargs: Any) -> LedgerAccess:
        nonlocal first
        access = original(**kwargs)
        assert not kwargs["session"].in_transaction()
        with claim:
            leader = first and kwargs["identity"].subject == subject
            if leader:
                first = False
        if leader:
            entered.set()
            if not release.wait(15):
                raise RuntimeError("Authorization gate was not released")
        return access

    monkeypatch.setattr(ledger_http, "require_ledger_access", authorize)
    return entered, release


def test_revocation_applies_next_request_in_both_apps(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    clients, headers, user_id, ledger_id = two_ledger_apps
    other_subject = str(uuid4())
    owned_rows[0].append(other_subject)
    _, other_user, other_ledger = member(
        provisioning_engine, ([other_subject], owned_rows[1]), "viewer"
    )
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(LedgerMembership),
            [
                {"user_id": user_id, "ledger_id": other_ledger, "role": "editor"},
                {"user_id": other_user, "ledger_id": ledger_id, "role": "viewer"},
            ],
        )
    for client in clients:
        assert (
            client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
            == 200
        )
        cast(FastAPI, client.app).state.ledger_probe_calls.clear()
    before = snapshot(provisioning_engine)
    with provisioning_engine.begin() as connection:
        assert (
            connection.execute(
                delete(LedgerMembership).where(
                    LedgerMembership.user_id == user_id,
                    LedgerMembership.ledger_id == ledger_id,
                )
            ).rowcount
            == 1
        )
    for _ in range(2):
        for client in clients:
            response = client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers)
            assert response.status_code == 404 and response.json() == NOT_FOUND
            assert cast(FastAPI, client.app).state.ledger_probe_calls == []
    after = snapshot(provisioning_engine)
    assert before[0] == after[0] and before[1] == after[1] and before[3] == after[3]
    with provisioning_engine.connect() as connection:
        memberships = set(
            connection.execute(
                select(
                    LedgerMembership.user_id,
                    LedgerMembership.ledger_id,
                    LedgerMembership.role,
                )
            )
        )
    assert memberships == {
        (other_user, other_ledger, "viewer"),
        (other_user, ledger_id, "viewer"),
        (user_id, other_ledger, "editor"),
    }


def test_committed_role_changes_and_regrant_are_fresh(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
) -> None:
    clients, headers, user_id, ledger_id = two_ledger_apps
    target = (
        LedgerMembership.user_id == user_id,
        LedgerMembership.ledger_id == ledger_id,
    )
    allowed = {
        "viewer": {"viewer"},
        "editor": {"viewer", "editor"},
        "owner": {"viewer", "editor", "owner"},
    }
    for stored in ("owner", "viewer", "editor", "owner"):
        with provisioning_engine.begin() as connection:
            connection.execute(
                update(LedgerMembership).where(*target).values(role=stored)
            )
        for client in clients:
            for minimum in ("viewer", "editor", "owner"):
                response = client.get(
                    f"/_test/ledgers/{ledger_id}/{minimum}", headers=headers
                )
                assert response.status_code == (
                    200 if minimum in allowed[stored] else 403
                )
                if response.status_code == 200:
                    assert response.json() == {
                        "user_id": str(user_id),
                        "ledger_id": str(ledger_id),
                        "role": stored,
                    }
    with provisioning_engine.begin() as connection:
        connection.execute(delete(LedgerMembership).where(*target))
    for client in clients:
        assert (
            client.get(
                f"/_test/ledgers/{ledger_id}/viewer", headers=headers
            ).status_code
            == 404
        )
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=ledger_id, role="viewer"
            )
        )
    for client in clients:
        response = client.get(f"/_test/ledgers/{ledger_id}/viewer", headers=headers)
        assert response.status_code == 200 and response.json()["role"] == "viewer"
        assert (
            client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
            == 403
        )


@pytest.mark.parametrize("operation", ["delete", "downgrade"])
@pytest.mark.parametrize("commit", [False, True], ids=["rollback", "commit"])
def test_uncommitted_membership_change_is_not_revocation(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    operation: str,
    commit: bool,
) -> None:
    clients, headers, user_id, ledger_id = two_ledger_apps
    target = (
        LedgerMembership.user_id == user_id,
        LedgerMembership.ledger_id == ledger_id,
    )
    statement = (
        delete(LedgerMembership).where(*target)
        if operation == "delete"
        else update(LedgerMembership).where(*target).values(role="viewer")
    )
    with provisioning_engine.connect() as connection, connection.begin() as transaction:
        connection.execute(statement)  # Holding the row lock establishes order.
        with ThreadPoolExecutor(max_workers=1) as workers:
            response = workers.submit(
                clients[0].get, f"/_test/ledgers/{ledger_id}/owner", headers=headers
            ).result(timeout=5)
        assert response.status_code == 200 and response.json()["role"] == "owner"
        if commit:
            transaction.commit()
        else:
            transaction.rollback()
    for client in clients:
        response = client.get(f"/_test/ledgers/{ledger_id}/owner", headers=headers)
        expected = (404 if operation == "delete" else 403) if commit else 200
        assert response.status_code == expected


def test_revocation_does_not_retroactively_cancel_authorized_request(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers, user_id, ledger_id = two_ledger_apps
    entered, release = hold_authorized(monkeypatch, owned_rows[0][0])
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(
            clients[0].get, f"/_test/ledgers/{ledger_id}/owner", headers=headers
        )
        try:
            assert entered.wait(5)

            def revoke() -> None:
                with provisioning_engine.begin() as connection:
                    connection.execute(
                        delete(LedgerMembership).where(
                            LedgerMembership.user_id == user_id,
                            LedgerMembership.ledger_id == ledger_id,
                        )
                    )

            workers.submit(revoke).result(timeout=5)
            response = workers.submit(
                clients[1].get, f"/_test/ledgers/{ledger_id}/viewer", headers=headers
            ).result(timeout=5)
            assert response.status_code == 404 and response.json() == NOT_FOUND
            assert (
                not first.done()
                and cast(FastAPI, clients[0].app).state.ledger_probe_calls == []
            )
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200


def test_different_users_do_not_share_authorization_state(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    signing_keys: list[SigningKey],
    claims: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers, user_id, ledger_id = two_ledger_apps
    other_subject = str(uuid4())
    owned_rows[0].append(other_subject)
    _, other_user, other_ledger = member(
        provisioning_engine, ([other_subject], owned_rows[1]), "viewer"
    )
    token = signing_keys[0].token({**claims, "sub": other_subject})
    other_headers = {"Authorization": "Bearer " + token}
    for client in clients:
        assert client.portal is not None
        client.portal.call(
            cast(FastAPI, client.app).state.identity_verifier.verify, token
        )
    entered, release = hold_authorized(monkeypatch, owned_rows[0][0])
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(
            clients[0].get, f"/_test/ledgers/{ledger_id}/owner", headers=headers
        )
        try:
            assert entered.wait(5)
            response = workers.submit(
                clients[0].get,
                f"/_test/ledgers/{other_ledger}/viewer",
                headers=other_headers,
            ).result(timeout=5)
            assert response.status_code == 200
            assert response.json() == {
                "user_id": str(other_user),
                "ledger_id": str(other_ledger),
                "role": "viewer",
            }
            assert not first.done()
            for client in clients:
                for denied_headers, target in [
                    (headers, other_ledger),
                    (other_headers, ledger_id),
                ]:
                    denied = client.get(
                        f"/_test/ledgers/{target}/viewer", headers=denied_headers
                    )
                    assert denied.status_code == 404 and denied.json() == NOT_FOUND
                assert (
                    client.get(
                        f"/_test/ledgers/{other_ledger}/owner", headers=other_headers
                    ).status_code
                    == 403
                )
                allowed = client.get(
                    f"/_test/ledgers/{ledger_id}/owner", headers=headers
                )
                assert allowed.json() == {
                    "user_id": str(user_id),
                    "ledger_id": str(ledger_id),
                    "role": "owner",
                }
        finally:
            release.set()
        assert first.result(timeout=5).json() == {
            "user_id": str(user_id),
            "ledger_id": str(ledger_id),
            "role": "owner",
        }


def test_actual_statement_timeout_fails_closed_and_recovers(
    two_ledger_apps: tuple[list[TestClient], dict[str, str], UUID, UUID],
    provisioning_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients, headers, _, ledger_id = two_ledger_apps
    app = cast(FastAPI, clients[0].app)
    engine = app.state.provisioning_engine
    original = Connection.execute
    states: list[str | None] = []
    before = snapshot(provisioning_engine)

    def execute(
        connection: Connection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if connection.engine is engine and "JOIN ledger_memberships" in str(statement):
            assert tuple(
                connection.exec_driver_sql(
                    "SELECT current_setting('transaction_isolation'), "
                    "current_setting('transaction_read_only'), "
                    "current_setting('timezone'), current_setting('lock_timeout'), "
                    "current_setting('statement_timeout')"
                ).one()
            ) == ("read committed", "on", "UTC", "5s", "10s")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '100ms'")
            try:
                connection.exec_driver_sql("SELECT pg_sleep(60)")
            except DBAPIError as error:
                states.append(getattr(error.orig, "sqlstate", None))
                raise
            pytest.fail("PostgreSQL did not cancel the statement")
        return original(connection, statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Connection, "execute", execute)
        response = clients[0].get(f"/_test/ledgers/{ledger_id}/owner", headers=headers)
    assert states == ["57014"]
    assert response.status_code == 503 and response.json() == {
        "error": {
            "code": "authorization_unavailable",
            "message": "Authorization unavailable.",
            "details": {},
        }
    }
    assert (
        response.headers["retry-after"] == "1"
        and response.headers["cache-control"] == "no-store"
    )
    assert app.state.ledger_probe_calls == []
    assert engine.pool.checkedout() == 0
    assert snapshot(provisioning_engine) == before
    with engine.connect() as connection:
        assert not connection.in_transaction()
        assert tuple(
            connection.exec_driver_sql(
                "SELECT current_setting('transaction_read_only'), "
                "current_setting('statement_timeout')"
            ).one()
        ) == ("off", "0")
    assert (
        clients[0].get(f"/_test/ledgers/{ledger_id}/owner", headers=headers).status_code
        == 200
    )
