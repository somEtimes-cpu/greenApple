from itertools import product
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
import pytest
from pydantic import ValidationError
from sqlalchemy import Connection, Engine, event, insert, select, text
from sqlalchemy.exc import IntegrityError, OperationalError, TimeoutError
from sqlalchemy.orm import Session
from test_provisioning_postgres import ISSUER, identity, run

from app.auth.ledger import (
    InsufficientLedgerRole,
    LedgerAccess,
    LedgerAuthorizationUnavailable,
    LedgerNotFound,
    Role,
    require_ledger_access,
)
from app.models import Category, Ledger, LedgerMembership, User
from app.provisioning.settings import ProvisioningSettings


def member(
    engine: Engine, owned: tuple[list[str], list[UUID]], role: str = "owner"
) -> tuple[str, UUID, UUID]:
    subject = owned[0][0]
    user_id, ledger_id = uuid4(), uuid4()
    owned[1].append(ledger_id)
    with engine.begin() as connection:
        connection.execute(
            insert(User).values(
                id=user_id,
                auth_subject=subject,
                email="same@example.invalid",
                display_name="Same",
            )
        )
        connection.execute(
            insert(Ledger).values(id=ledger_id, name="Personal", timezone="UTC")
        )
        connection.execute(
            insert(LedgerMembership).values(
                user_id=user_id, ledger_id=ledger_id, role=role
            )
        )
    return subject, user_id, ledger_id


def authorize(
    engine: Engine, subject: str, ledger_id: UUID, minimum: Role = "viewer"
) -> LedgerAccess:
    with Session(engine) as session:
        access = require_ledger_access(
            identity=identity(
                subject, email="changed@example.invalid", display_name="Changed"
            ),
            ledger_id=ledger_id,
            minimum_role=minimum,
            session=session,
            trusted_issuer=ISSUER,
        )
        assert not session.in_transaction()
        return access


def snapshot(engine: Engine) -> list[list[Any]]:
    with engine.connect() as connection:
        return [
            list(
                connection.execute(
                    select(model).order_by(
                        model.__table__.c.id
                        if model is not LedgerMembership
                        else model.__table__.c.ledger_id
                    )
                )
            )
            for model in (User, Ledger, LedgerMembership, Category)
        ]


@pytest.mark.parametrize(
    "stored,minimum", product(("viewer", "editor", "owner"), repeat=2)
)
def test_subject_membership_and_role_resolution(
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    stored: str,
    minimum: str,
) -> None:
    subject, user_id, ledger_id = member(provisioning_engine, owned_rows, stored)
    allowed = {
        ("viewer", "viewer"),
        ("editor", "viewer"),
        ("editor", "editor"),
        ("owner", "viewer"),
        ("owner", "editor"),
        ("owner", "owner"),
    }
    if (stored, minimum) in allowed:
        access = authorize(provisioning_engine, subject, ledger_id, cast(Role, minimum))
        assert access.model_dump() == {
            "user_id": user_id,
            "ledger_id": ledger_id,
            "role": stored,
        }
    else:
        with pytest.raises(InsufficientLedgerRole):
            authorize(provisioning_engine, subject, ledger_id, cast(Role, minimum))
    other_subject = subject.upper()
    owned_rows[0].append(other_subject)
    with provisioning_engine.begin() as connection:
        connection.execute(
            insert(User).values(
                id=uuid4(),
                auth_subject=other_subject,
                email="same@example.invalid",
                display_name="Same",
            )
        )
    for absent_subject, target in [
        (other_subject, ledger_id),
        (str(uuid4()), ledger_id),
        (subject, uuid4()),
    ]:
        with pytest.raises(LedgerNotFound):
            authorize(provisioning_engine, absent_subject, target)


def test_authorization_has_no_persistence_effects(
    provisioning_engine: Engine, owned_rows: tuple[list[str], list[UUID]]
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows, "viewer")
    before = snapshot(provisioning_engine)
    authorize(provisioning_engine, subject, ledger_id)
    with pytest.raises(InsufficientLedgerRole):
        authorize(provisioning_engine, subject, ledger_id, "owner")
    with pytest.raises(LedgerNotFound):
        authorize(provisioning_engine, subject, uuid4())
    assert snapshot(provisioning_engine) == before


@pytest.mark.parametrize("pending", [False, True], ids=["empty", "pending-sql"])
@pytest.mark.parametrize("missing", [False, True], ids=["member", "missing"])
def test_connection_owned_transaction_is_rejected_untouched(
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    pending: bool,
    missing: bool,
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows)
    pending_subject = str(uuid4())
    owned_rows[0].append(pending_subject)
    with provisioning_engine.connect() as connection, connection.begin() as transaction:
        if pending:
            connection.execute(insert(User).values(auth_subject=pending_subject))
        with Session(connection) as session:
            assert not session.in_transaction()
            operations: list[str] = []

            def sql(*args: Any) -> None:
                operations.append("sql")

            def lifecycle(*args: Any) -> None:
                operations.append("transaction-end")

            event.listen(connection, "before_cursor_execute", sql)
            event.listen(connection, "commit", lifecycle)
            event.listen(connection, "rollback", lifecycle)
            try:
                with pytest.raises(ValueError):
                    require_ledger_access(
                        identity=identity(subject),
                        ledger_id=uuid4() if missing else ledger_id,
                        minimum_role="viewer",
                        session=session,
                        trusted_issuer=ISSUER,
                    )
                assert operations == []
                assert not session.in_transaction() and transaction.is_active
            finally:
                event.remove(connection, "before_cursor_execute", sql)
                event.remove(connection, "commit", lifecycle)
                event.remove(connection, "rollback", lifecycle)
        assert transaction.is_active
        assert (
            connection.scalar(
                select(User.id).where(User.auth_subject == pending_subject)
            )
            is not None
        ) == pending
        assert tuple(
            connection.exec_driver_sql(
                "SELECT current_setting('transaction_read_only'), "
                "current_setting('lock_timeout'), current_setting('statement_timeout')"
            ).one()
        ) == ("off", "0", "0")
        transaction.rollback()
    with provisioning_engine.connect() as connection:
        assert (
            connection.scalar(
                select(User.id).where(User.auth_subject == pending_subject)
            )
            is None
        )


def test_inactive_connection_bound_session_completes_authorization(
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows)
    with provisioning_engine.connect() as connection, Session(connection) as session:
        access = require_ledger_access(
            identity=identity(subject),
            ledger_id=ledger_id,
            minimum_role="owner",
            session=session,
            trusted_issuer=ISSUER,
        )
        assert access.role == "owner"
        assert not session.in_transaction() and not connection.in_transaction()


@pytest.mark.parametrize("state", ["dirty", "deleted", "failed"])
def test_persistent_or_failed_caller_work_is_untouched(
    provisioning_engine: Engine, owned_rows: tuple[list[str], list[UUID]], state: str
) -> None:
    subject, user_id, ledger_id = member(provisioning_engine, owned_rows)
    with Session(provisioning_engine) as session:
        user = session.get(User, user_id)
        assert user is not None
        if state == "dirty":
            user.display_name = "Caller change"
        elif state == "deleted":
            session.delete(user)
        else:
            session.add(User(auth_subject=subject))
            with pytest.raises(IntegrityError):
                session.flush()
        transaction = session.get_transaction()
        pending = (set(session.new), set(session.dirty), set(session.deleted))
        operations: list[str] = []

        def sql(*args: Any) -> None:
            operations.append("sql")

        def lifecycle(*args: Any) -> None:
            operations.append("lifecycle")

        event.listen(provisioning_engine, "before_cursor_execute", sql)
        for operation in ("before_flush", "before_commit", "after_rollback"):
            event.listen(session, operation, lifecycle)
        try:
            with pytest.raises(ValueError):
                require_ledger_access(
                    identity=identity(subject),
                    ledger_id=ledger_id,
                    minimum_role="viewer",
                    session=session,
                    trusted_issuer=ISSUER,
                )
            assert operations == []
            assert session.get_transaction() is transaction
            assert (
                set(session.new),
                set(session.dirty),
                set(session.deleted),
            ) == pending
        finally:
            event.remove(provisioning_engine, "before_cursor_execute", sql)
            for operation in ("before_flush", "before_commit", "after_rollback"):
                event.remove(session, operation, lifecycle)
            session.rollback()


def test_transaction_policy_precedes_membership_sql(
    provisioning_engine: Engine, owned_rows: tuple[list[str], list[UUID]]
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows)
    statements: list[str] = []
    observed: list[tuple[str, ...]] = []

    def inspect_policy(
        connection: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        statements.append(statement)
        if "JOIN ledger_memberships" in statement:
            driver = connection.connection.driver_connection
            assert driver is not None
            with driver.cursor() as inspector:
                inspector.execute(
                    "SELECT current_setting('transaction_isolation'), "
                    "current_setting('transaction_read_only'), "
                    "current_setting('timezone'), current_setting('lock_timeout'), "
                    "current_setting('statement_timeout')"
                )
                observed.append(tuple(inspector.fetchone()))

    event.listen(provisioning_engine, "before_cursor_execute", inspect_policy)
    try:
        authorize(provisioning_engine, subject, ledger_id)
    finally:
        event.remove(provisioning_engine, "before_cursor_execute", inspect_policy)
    assert observed == [("read committed", "on", "UTC", "5s", "10s")]
    assert statements[:3] == [
        "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY",
        "SET LOCAL lock_timeout = '5s'",
        "SET LOCAL statement_timeout = '10s'",
    ]
    assert len(statements) == 4 and "JOIN ledger_memberships" in statements[3]
    assert "FOR UPDATE" not in statements[3] and "FOR SHARE" not in statements[3]


def test_read_only_is_enforced_by_postgres(
    provisioning_engine: Engine, owned_rows: tuple[list[str], list[UUID]]
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows)
    synthetic_subject = str(uuid4())

    def write(
        connection: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if "JOIN ledger_memberships" in statement:
            cursor.execute(
                "INSERT INTO users (id,auth_subject) VALUES (%s,%s)",
                (uuid4(), synthetic_subject),
            )

    event.listen(provisioning_engine, "before_cursor_execute", write)
    try:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction) as error:
            authorize(provisioning_engine, subject, ledger_id)
        assert error.value.sqlstate == "25006"
    finally:
        event.remove(provisioning_engine, "before_cursor_execute", write)
    with provisioning_engine.connect() as connection:
        assert (
            connection.scalar(
                select(User.id).where(User.auth_subject == synthetic_subject)
            )
            is None
        )


def test_transaction_settings_end_before_pool_reuse(
    provisioning_engine: Engine,
    provisioning_settings: ProvisioningSettings,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows, "viewer")

    def connection_state() -> tuple[Any, ...]:
        with provisioning_engine.connect() as connection:
            return tuple(
                connection.execute(
                    text(
                        "SELECT pg_backend_pid(), "
                        "current_setting('transaction_isolation'), "
                        "current_setting('transaction_read_only'), "
                        "current_setting('lock_timeout'), "
                        "current_setting('statement_timeout')"
                    )
                ).one()
            )

    initial = connection_state()
    authorize(provisioning_engine, subject, ledger_id)
    assert connection_state() == initial
    for exception in (LedgerNotFound, InsufficientLedgerRole):
        with pytest.raises(exception):
            authorize(
                provisioning_engine,
                subject,
                uuid4() if exception is LedgerNotFound else ledger_id,
                "owner",
            )
        assert connection_state() == initial
    original = Connection.execute

    def fail(connection: Connection, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if "JOIN ledger_memberships" in str(statement):
            raise RuntimeError("private-sentinel")
        return original(connection, statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Connection, "execute", fail)
        with pytest.raises(RuntimeError):
            authorize(provisioning_engine, subject, ledger_id)
    assert connection_state() == initial
    new_subject = str(uuid4())
    owned_rows[0].append(new_subject)
    assert run(provisioning_engine, provisioning_settings, new_subject)[1] == "created"


@pytest.mark.parametrize(
    "phase,error,expected",
    [
        (
            "acquisition",
            TimeoutError("private-sentinel"),
            LedgerAuthorizationUnavailable,
        ),
        (
            "acquisition",
            OperationalError(None, None, psycopg.OperationalError("private-sentinel")),
            LedgerAuthorizationUnavailable,
        ),
        (
            "statement",
            OperationalError(
                None, None, psycopg.errors.QueryCanceled("private-sentinel")
            ),
            LedgerAuthorizationUnavailable,
        ),
        (
            "statement",
            OperationalError(None, None, psycopg.OperationalError("private-sentinel")),
            OperationalError,
        ),
        (
            "statement",
            IntegrityError(None, None, psycopg.IntegrityError("private-sentinel")),
            IntegrityError,
        ),
        (
            "end",
            psycopg.errors.SerializationFailure("private-sentinel"),
            LedgerAuthorizationUnavailable,
        ),
        ("end", psycopg.OperationalError("private-sentinel"), OperationalError),
    ],
)
def test_authorization_errors_fail_closed(
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    error: Exception,
    expected: type[Exception],
) -> None:
    subject, _, ledger_id = member(provisioning_engine, owned_rows)
    original = Connection.execute

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise error

    def execute(
        connection: Connection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if "JOIN ledger_memberships" in str(statement):
            raise error
        return original(connection, statement, *args, **kwargs)

    with Session(provisioning_engine) as session:
        with monkeypatch.context() as patch:
            if phase == "acquisition":
                patch.setattr(session, "connection", fail)
            elif phase == "statement":
                patch.setattr(Connection, "execute", execute)
            else:
                patch.setattr(provisioning_engine.dialect, "do_commit", fail)
            with pytest.raises(expected):
                require_ledger_access(
                    identity=identity(subject),
                    ledger_id=ledger_id,
                    minimum_role="viewer",
                    session=session,
                    trusted_issuer=ISSUER,
                )
        assert not session.in_transaction()
    assert authorize(provisioning_engine, subject, ledger_id).role == "owner"


def test_invalid_stored_role_is_internal_not_denial(
    provisioning_engine: Engine,
    owned_rows: tuple[list[str], list[UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subject, user_id, ledger_id = member(provisioning_engine, owned_rows)
    original = Connection.execute

    def corrupt(
        connection: Connection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        if "JOIN ledger_memberships" in str(statement):
            return SimpleNamespace(
                one_or_none=lambda: SimpleNamespace(
                    _mapping={
                        "user_id": user_id,
                        "ledger_id": ledger_id,
                        "role": "private-sentinel",
                    }
                )
            )
        return original(connection, statement, *args, **kwargs)

    monkeypatch.setattr(Connection, "execute", corrupt)
    with pytest.raises(ValidationError):
        authorize(provisioning_engine, subject, ledger_id)
