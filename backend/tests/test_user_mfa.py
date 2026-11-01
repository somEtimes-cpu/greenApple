"""Persisted account MFA policy with real signed tokens and tenant authorization."""

from collections.abc import Iterator
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from test_account_deletion import (
    AccountSetup,
    account_setup,  # noqa: F401
    assert_error,
    ledger_rows,
)

from app.models import AuditEvent, Category, User


@pytest.fixture
def mfa_setup(account_setup: AccountSetup) -> Iterator[AccountSetup]:  # noqa: F811
    with account_setup.engine.begin() as connection:
        connection.execute(
            update(Category)
            .where(
                Category.ledger_id.in_(
                    (account_setup.ledger, account_setup.other_ledger)
                ),
                Category.name == "Unclassified",
            )
            .values(is_system=True)
        )
    try:
        yield account_setup
    finally:
        with account_setup.engine.begin() as connection:
            connection.execute(
                delete(AuditEvent).where(
                    AuditEvent.ledger_id.is_(None),
                    AuditEvent.user_id.in_(
                        (
                            account_setup.user,
                            account_setup.other_user,
                            account_setup.member,
                        )
                    ),
                )
            )


def signed_headers(
    setup: AccountSetup,
    *,
    aal: str = "aal2",
    user: UUID | None = None,
    age: int = 0,
) -> dict[str, str]:
    issued_at = setup.claims["iat"]
    assert isinstance(issued_at, int)
    claims = {
        **setup.claims,
        "sub": str(user or setup.user),
        "iat": issued_at - age,
        "aal": aal,
        "amr": [{"method": "password", "timestamp": issued_at - age}],
        "user_metadata": {"mfa_required": False, "aal": "aal2"},
    }
    return {"Authorization": "Bearer " + setup.signing_key.token(claims)}


def policy_rows(setup: AccountSetup) -> list[dict[str, Any]]:
    with setup.engine.connect() as connection:
        return [
            dict(row)
            for row in connection.execute(
                select(AuditEvent)
                .where(
                    AuditEvent.event_type == "account.mfa_policy_updated",
                    AuditEvent.user_id.in_(
                        (setup.user, setup.other_user, setup.member)
                    ),
                )
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).mappings()
        ]


def test_persisted_policy_blocks_old_and_refreshed_password_only_tokens(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    old = signed_headers(setup, aal="aal1", age=60)
    refreshed = signed_headers(setup, aal="aal1")
    data_path = f"/api/v1/ledgers/{setup.ledger}/categories"
    assert setup.client.get(data_path, headers=old).status_code == 200
    before = ledger_rows(setup.engine, setup.ledger)
    response = setup.client.post(
        "/api/v1/me/mfa", headers=signed_headers(setup), json={"required": True}
    )
    assert response.status_code == 204, response.text
    for headers in (old, refreshed):
        assert_error(setup.client.get(data_path, headers=headers), 401, "mfa_required")
        assert_error(
            setup.client.get("/api/v1/me", headers=headers), 401, "mfa_required"
        )
        assert_error(
            setup.client.request(
                "DELETE",
                "/api/v1/me",
                headers=headers,
                json={"confirmation": "DELETE MY DATA"},
            ),
            401,
            "mfa_required",
        )
    assert ledger_rows(setup.engine, setup.ledger) == before
    assert setup.storage.calls == []
    with Session(setup.engine) as session:
        user = session.get(User, setup.user)
        assert user is not None and user.mfa_required is True
    assert (
        setup.client.get(
            f"/api/v1/ledgers/{setup.other_ledger}/categories",
            headers=signed_headers(setup, aal="aal1", user=setup.other_user),
        ).status_code
        == 200
    )


def test_aal2_enable_disable_preserves_data_and_writes_minimal_audit(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    before = ledger_rows(setup.engine, setup.ledger)
    for required in (True, False):
        response = setup.client.post(
            "/api/v1/me/mfa",
            headers={**signed_headers(setup), "X-User-ID": str(setup.other_user)},
            json={"required": required},
        )
        assert response.status_code == 204, response.text
        assert response.content == b""
        assert response.headers["cache-control"] == "no-store"
        with Session(setup.engine) as session:
            user, other = (
                session.get(User, setup.user),
                session.get(User, setup.other_user),
            )
            assert user is not None and user.mfa_required is required
            assert other is not None and other.mfa_required is False
        assert (
            setup.client.get(
                f"/api/v1/ledgers/{setup.ledger}/categories",
                headers=signed_headers(setup),
            ).status_code
            == 200
        )
        assert (
            setup.client.get("/api/v1/me", headers=signed_headers(setup)).status_code
            == 200
        )
    for path in ("/api/v1/me", f"/api/v1/ledgers/{setup.ledger}/categories"):
        assert (
            setup.client.get(
                path, headers=signed_headers(setup, aal="aal1")
            ).status_code
            == 200
        )
    audits = policy_rows(setup)
    assert [row["metadata_json"] for row in audits] == [
        {"required": True},
        {"required": False},
    ]
    for row in audits:
        assert row["ledger_id"] is None
        assert row["user_id"] == setup.user
        assert row["resource_id"] is None
        assert row["resource_type"] == "user"
        assert row["event_type"] == "account.mfa_policy_updated"
    assert ledger_rows(setup.engine, setup.ledger) == before


@pytest.mark.parametrize("enforce", [True, False])
@pytest.mark.parametrize("required", [True, False])
def test_aal1_cannot_change_policy_even_when_enforcement_is_off(
    mfa_setup: AccountSetup, enforce: bool, required: bool
) -> None:
    setup = mfa_setup
    cast(FastAPI, setup.client.app).state.require_aal2_for_enrolled = enforce
    with setup.engine.begin() as connection:
        connection.execute(
            update(User).where(User.id == setup.user).values(mfa_required=not required)
        )
    response = setup.client.post(
        "/api/v1/me/mfa",
        headers=signed_headers(setup, aal="aal1"),
        json={"required": required},
    )
    assert_error(response, 401, "mfa_required")
    with Session(setup.engine) as session:
        user = session.get(User, setup.user)
        assert user is not None and user.mfa_required is not required
    assert policy_rows(setup) == []


def test_policy_off_bypasses_persisted_gate_but_keeps_flag(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    cast(FastAPI, setup.client.app).state.require_aal2_for_enrolled = False
    assert (
        setup.client.post(
            "/api/v1/me/mfa", headers=signed_headers(setup), json={"required": True}
        ).status_code
        == 204
    )
    headers = signed_headers(setup, aal="aal1")
    for path in ("/api/v1/me", f"/api/v1/ledgers/{setup.ledger}/categories"):
        assert setup.client.get(path, headers=headers).status_code == 200
    with Session(setup.engine) as session:
        user = session.get(User, setup.user)
        assert user is not None and user.mfa_required is True


def test_signed_subject_can_change_only_its_own_existing_account(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    response = setup.client.post(
        "/api/v1/me/mfa",
        headers=signed_headers(setup, user=setup.other_user),
        json={"required": True},
    )
    assert response.status_code == 204, response.text
    with Session(setup.engine) as session:
        user, other = session.get(User, setup.user), session.get(User, setup.other_user)
        assert user is not None and user.mfa_required is False
        assert other is not None and other.mfa_required is True
    missing = uuid4()
    assert_error(
        setup.client.post(
            "/api/v1/me/mfa",
            headers=signed_headers(setup, user=missing),
            json={"required": True},
        ),
        404,
        "not_found",
    )
    with Session(setup.engine) as session:
        assert (
            session.scalar(select(User.id).where(User.auth_subject == str(missing)))
            is None
        )
    assert len(policy_rows(setup)) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"required": None},
        {"required": "true"},
        {"required": 1},
        [],
        {"required": True, "user_id": "client-selected-user"},
        {"required": False, "ledger_id": "client-selected-ledger"},
    ],
)
def test_policy_update_rejects_nonboolean_or_extra_input(
    mfa_setup: AccountSetup, payload: Any
) -> None:
    setup = mfa_setup
    response = setup.client.post(
        "/api/v1/me/mfa", headers=signed_headers(setup), json=payload
    )
    assert_error(response, 422, "validation_error")
    with Session(setup.engine) as session:
        user = session.get(User, setup.user)
        assert user is not None and user.mfa_required is False
    assert policy_rows(setup) == []


def test_policy_update_has_bounded_body_and_write_admission(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    headers = {**signed_headers(setup), "Content-Type": "application/json"}
    assert_error(
        setup.client.post("/api/v1/me/mfa", headers=headers, content=b" " * 1025),
        413,
        "request_body_too_large",
    )
    assert_error(
        setup.client.post("/api/v1/me/mfa", headers=headers, content=b"{"),
        422,
        "validation_error",
    )
    app = cast(FastAPI, setup.client.app)
    app.state.rate_limit_store.eval.return_value = 60
    assert_error(
        setup.client.post("/api/v1/me/mfa", headers=headers, json={"required": True}),
        429,
        "rate_limited",
    )
    assert policy_rows(setup) == []


def test_policy_update_requires_authentication(mfa_setup: AccountSetup) -> None:
    setup = mfa_setup
    assert_error(
        setup.client.post("/api/v1/me/mfa", json={"required": True}),
        401,
        "authentication_required",
    )
    assert policy_rows(setup) == []


def test_policy_flag_and_audit_roll_back_together_on_commit_failure(
    mfa_setup: AccountSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = mfa_setup
    engine = cast(FastAPI, setup.client.app).state.provisioning_engine
    policy_changed = False
    original_commit = engine.dialect.do_commit

    def executed(connection: Any, cursor: Any, statement: str, *args: Any) -> None:
        nonlocal policy_changed
        if statement.startswith("UPDATE users ") and "mfa_required" in statement:
            policy_changed = True

    def commit(connection: Any) -> None:
        if policy_changed:
            raise RuntimeError("synthetic MFA commit failure")
        original_commit(connection)

    event.listen(engine, "after_cursor_execute", executed)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(engine.dialect, "do_commit", commit)
            response = setup.client.post(
                "/api/v1/me/mfa", headers=signed_headers(setup), json={"required": True}
            )
    finally:
        event.remove(engine, "after_cursor_execute", executed)
    assert policy_changed
    assert response.status_code == 500
    assert "synthetic MFA commit failure" not in response.text
    with Session(setup.engine) as session:
        user = session.get(User, setup.user)
        assert user is not None and user.mfa_required is False
    assert policy_rows(setup) == []


def test_account_deletion_removes_identity_from_global_mfa_audit(
    mfa_setup: AccountSetup,
) -> None:
    setup = mfa_setup
    headers = signed_headers(setup)
    assert (
        setup.client.post(
            "/api/v1/me/mfa", headers=headers, json={"required": True}
        ).status_code
        == 204
    )
    audits = policy_rows(setup)
    assert len(audits) == 1
    audit_ids = [row["id"] for row in audits]
    try:
        response = setup.client.request(
            "DELETE",
            "/api/v1/me",
            headers=headers,
            json={"confirmation": "DELETE MY DATA"},
        )
        assert response.status_code == 204, response.text
        with Session(setup.engine) as session:
            assert session.get(User, setup.user) is None
            retained = session.scalars(
                select(AuditEvent).where(AuditEvent.id.in_(audit_ids))
            ).one()
            assert retained.ledger_id is None
            assert retained.user_id is None
            assert retained.resource_id is None
            assert retained.metadata_json == {"required": True}
    finally:
        with setup.engine.begin() as connection:
            connection.execute(delete(AuditEvent).where(AuditEvent.id.in_(audit_ids)))
