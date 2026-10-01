from itertools import product
from typing import cast
from uuid import uuid4

import psycopg
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session
from test_provisioning_postgres import ISSUER, identity

from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerAccess,
    Role,
    require_ledger_access,
    require_minimum_role,
)
from app.db.errors import database_unavailable
from app.models import User


def test_ledger_access_is_immutable_and_strict() -> None:
    user_id, ledger_id = uuid4(), uuid4()
    access = LedgerAccess(user_id=user_id, ledger_id=ledger_id, role="owner")
    assert access.model_dump() == {
        "user_id": user_id,
        "ledger_id": ledger_id,
        "role": "owner",
    }
    with pytest.raises(ValidationError):
        access.role = "viewer"
    for changes in (
        {"user_id": str(user_id)},
        {"ledger_id": str(ledger_id)},
        {"role": "admin"},
        {"subject": "private-sentinel"},
    ):
        with pytest.raises(ValidationError):
            LedgerAccess.model_validate({**access.model_dump(), **changes})


@pytest.mark.parametrize(
    "stored,minimum", product(("viewer", "editor", "owner"), repeat=2)
)
def test_minimum_role_matrix(stored: str, minimum: str) -> None:
    access = LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role=cast(Role, stored))
    allowed = {
        ("viewer", "viewer"),
        ("editor", "viewer"),
        ("editor", "editor"),
        ("owner", "viewer"),
        ("owner", "editor"),
        ("owner", "owner"),
    }
    if (stored, minimum) in allowed:
        require_minimum_role(access=access, minimum_role=cast(Role, minimum))
    else:
        with pytest.raises(InsufficientLedgerRole):
            require_minimum_role(access=access, minimum_role=cast(Role, minimum))


def test_invalid_required_role_fails_closed() -> None:
    access = LedgerAccess(user_id=uuid4(), ledger_id=uuid4(), role="owner")
    with pytest.raises(ValueError) as caught:
        require_minimum_role(access=access, minimum_role=cast(Role, "private-sentinel"))
    assert "private-sentinel" not in str(caught.value)


@pytest.mark.parametrize(
    "driver_error",
    [
        psycopg.OperationalError("private-sentinel"),
        psycopg.InterfaceError("private-sentinel"),
    ],
)
def test_driver_errors_without_sqlstate_require_acquisition_or_invalidation(
    driver_error: Exception,
) -> None:
    error = DBAPIError(None, None, driver_error)
    assert not database_unavailable(error)
    assert database_unavailable(error, during_acquisition=True)
    assert database_unavailable(
        DBAPIError(None, None, driver_error, connection_invalidated=True)
    )


@pytest.mark.parametrize(
    "error",
    [
        OperationalError(None, None, RuntimeError("private-sentinel")),
        DBAPIError(None, None, RuntimeError("private-sentinel")),
        IntegrityError(None, None, psycopg.IntegrityError("private-sentinel")),
    ],
)
def test_arbitrary_database_defects_are_not_availability(error: DBAPIError) -> None:
    assert not database_unavailable(error, during_acquisition=True)
    assert not database_unavailable(error)


@pytest.mark.parametrize("defect", ["issuer", "role"])
def test_issuer_and_role_guards_precede_acquisition(
    monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Guard failure must not acquire a connection")

    monkeypatch.setattr(Session, "connection", forbidden)
    with Session() as session, pytest.raises(ValueError) as error:
        require_ledger_access(
            identity=identity("private-sentinel"),
            ledger_id=uuid4(),
            minimum_role=cast(
                Role, "private-sentinel" if defect == "role" else "viewer"
            ),
            session=session,
            trusted_issuer="private-sentinel" if defect == "issuer" else ISSUER,
        )
    assert "private-sentinel" not in str(error.value)


@pytest.mark.parametrize("pending", [False, True])
def test_active_or_pending_session_is_rejected(
    pending: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session() as session:
        user = User(auth_subject="private-sentinel")
        if pending:
            session.add(user)
        else:
            session.begin()
        transaction = session.get_transaction()

        def forbidden(*args: object, **kwargs: object) -> None:
            pytest.fail("Authorization must not touch caller work")

        with monkeypatch.context() as patch:
            for operation in ("connection", "flush", "commit", "rollback"):
                patch.setattr(session, operation, forbidden)
            with pytest.raises(ValueError):
                require_ledger_access(
                    identity=identity("subject"),
                    ledger_id=uuid4(),
                    minimum_role="viewer",
                    session=session,
                    trusted_issuer=ISSUER,
                )
        assert session.get_transaction() is transaction
        if pending:
            assert user in session.new
