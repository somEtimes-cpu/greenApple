from itertools import product
from typing import cast
from uuid import uuid4

import psycopg
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerAccess,
    Role,
    require_minimum_role,
)
from app.db.errors import database_unavailable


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
