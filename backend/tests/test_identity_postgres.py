import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, insert, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.base import Executable

from alembic import command
from app.models import Ledger, LedgerMembership, User


def _checked_test_database_url(raw_url: str) -> str:
    url = make_url(raw_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in {"127.0.0.1", "localhost"}
        or url.database is None
        or not (url.database.startswith("pei_") and url.database.endswith("_test"))
        or url.query
    ):
        raise ValueError("PEI-010 tests require a local PostgreSQL pei_*_test database")
    return raw_url


def _require_empty_schema(connection: Connection) -> None:
    occupied = connection.execute(
        text(
            "SELECT count(*) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE left(n.nspname, 3) <> 'pg_' "
            "AND n.nspname <> 'information_schema' "
            "AND c.relkind IN ('r', 'p', 'v', 'm', 'S')"
        )
    ).scalar_one()
    if occupied:
        raise ValueError("PEI-010 PostgreSQL test database is not empty")


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    raw_url = os.environ.get("PEI_TEST_DATABASE_URL")
    if raw_url is None:
        pytest.skip(
            "PEI_TEST_DATABASE_URL is required for PostgreSQL integration tests"
        )
    engine = create_engine(_checked_test_database_url(raw_url))
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", raw_url.replace("%", "%%"))
    try:
        with engine.connect() as connection:
            _require_empty_schema(connection)
        command.upgrade(config, "head")
        try:
            yield engine
        finally:
            command.downgrade(config, "base")
    finally:
        engine.dispose()


def _identity_pair(
    connection: Connection, *, subject: str = "subject"
) -> tuple[UUID, UUID]:
    user_id, ledger_id = uuid4(), uuid4()
    connection.execute(insert(User).values(id=user_id, auth_subject=subject))
    connection.execute(
        insert(Ledger).values(id=ledger_id, name="Personal", timezone="America/Chicago")
    )
    return user_id, ledger_id


def _reject(connection: Connection, statement: Executable, sqlstate: str) -> None:
    with pytest.raises(DBAPIError) as caught, connection.begin_nested():
        connection.execute(statement)
    assert getattr(caught.value.orig, "sqlstate", None) == sqlstate


@pytest.mark.parametrize(
    "raw_url",
    (
        "sqlite:///pei_010_test",
        "postgresql+psycopg://localhost/production",
        "postgresql+psycopg://db.example.com/pei_010_test",
        "postgresql+psycopg://localhost/pei_010_test?options=-csearch_path%3Dpublic",
    ),
)
def test_postgres_fixture_refuses_suspicious_targets(raw_url: str) -> None:
    with pytest.raises(ValueError, match="local PostgreSQL"):
        _checked_test_database_url(raw_url)


def test_postgres_fixture_refuses_nonempty_schema(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection:
        with pytest.raises(ValueError, match="not empty"):
            _require_empty_schema(connection)
    assert "users" in inspect(postgres_engine).get_table_names()


def test_postgres_fixture_refuses_pgdata_and_preserves_data(
    postgres_engine: Engine,
) -> None:
    # Move only this fixture's tables; rollback restores them even on failure.
    with postgres_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("CREATE SCHEMA pgdata"))
            tables = ("users", "ledgers", "ledger_memberships", "alembic_version")
            for table in tables:
                connection.execute(
                    text(f"ALTER TABLE public.{table} SET SCHEMA pgdata")
                )
            connection.execute(text("SET LOCAL search_path TO pgdata"))
            user_id, ledger_id = _identity_pair(connection, subject="preserve-me")
            connection.execute(
                insert(LedgerMembership).values(
                    user_id=user_id, ledger_id=ledger_id, role="owner"
                )
            )
            assert inspect(connection).get_table_names(schema="public") == []
            assert (
                connection.execute(text("SELECT current_schema()")).scalar_one()
                == "pgdata"
            )

            with pytest.raises(ValueError, match="not empty"):
                _require_empty_schema(connection)

            assert set(inspect(connection).get_table_names(schema="pgdata")) == set(
                tables
            )
            assert (
                connection.execute(select(User.auth_subject)).scalar_one()
                == "preserve-me"
            )
            assert connection.execute(select(Ledger.id)).scalar_one() == ledger_id
            assert (
                connection.execute(select(LedgerMembership.role)).scalar_one()
                == "owner"
            )
            assert (
                connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "20260928_0001"
            )
        finally:
            transaction.rollback()


def test_postgres_migration_created_tables_and_membership_lookup_index(
    postgres_engine: Engine,
) -> None:
    inspector = inspect(postgres_engine)
    assert {"users", "ledgers", "ledger_memberships"}.issubset(
        inspector.get_table_names()
    )
    assert any(
        index["column_names"] == ["user_id"]
        for index in inspector.get_indexes("ledger_memberships")
    )
    assert any(
        check["name"] == "ck_ledgers_base_currency_length"
        and "length" in check["sqltext"]
        and "base_currency" in check["sqltext"]
        for check in inspector.get_check_constraints("ledgers")
    )


def test_postgres_accepts_only_membership_roles(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection, connection.begin():
        ledger_id = uuid4()
        connection.execute(
            insert(Ledger).values(id=ledger_id, name="Shared", timezone="UTC")
        )
        for role in ("owner", "editor", "viewer"):
            user_id = uuid4()
            connection.execute(insert(User).values(id=user_id, auth_subject=role))
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=ledger_id, user_id=user_id, role=role
                )
            )
        assert set(connection.execute(select(LedgerMembership.role)).scalars()) == {
            "owner",
            "editor",
            "viewer",
        }
        invalid_user_id = uuid4()
        connection.execute(
            insert(User).values(id=invalid_user_id, auth_subject="invalid-role")
        )
        _reject(
            connection,
            insert(LedgerMembership).values(
                ledger_id=ledger_id, user_id=invalid_user_id, role="administrator"
            ),
            "23514",
        )
        connection.rollback()


def test_postgres_rejects_duplicate_membership_and_foreign_keys(
    postgres_engine: Engine,
) -> None:
    with postgres_engine.connect() as connection:
        with connection.begin():
            user_id, ledger_id = _identity_pair(connection)
            membership = insert(LedgerMembership).values(
                ledger_id=ledger_id, user_id=user_id, role="owner"
            )
            connection.execute(membership)
            _reject(connection, membership, "23505")
            _reject(
                connection,
                insert(LedgerMembership).values(
                    ledger_id=ledger_id, user_id=uuid4(), role="owner"
                ),
                "23503",
            )
            _reject(
                connection,
                insert(LedgerMembership).values(
                    ledger_id=uuid4(), user_id=user_id, role="owner"
                ),
                "23503",
            )
            connection.rollback()


def test_postgres_enforces_auth_subject_uniqueness(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection:
        with connection.begin():
            connection.execute(insert(User).values(id=uuid4(), auth_subject="same"))
            _reject(
                connection,
                insert(User).values(id=uuid4(), auth_subject="same"),
                "23505",
            )
            connection.rollback()


def test_postgres_enforces_currency_default_length_and_required_timezone(
    postgres_engine: Engine,
) -> None:
    with postgres_engine.connect() as connection:
        with connection.begin():
            ledger_id = uuid4()
            connection.execute(
                insert(Ledger).values(id=ledger_id, name="Personal", timezone="UTC")
            )
            assert (
                connection.execute(
                    select(Ledger.base_currency).where(Ledger.id == ledger_id)
                ).scalar_one()
                == "USD"
            )
            for currency, sqlstate in (
                (None, "23502"),
                ("US", "23514"),
                ("USDX", "22001"),
            ):
                _reject(
                    connection,
                    insert(Ledger).values(
                        id=uuid4(),
                        name="Invalid",
                        timezone="UTC",
                        base_currency=currency,
                    ),
                    sqlstate,
                )
            _reject(
                connection,
                insert(Ledger).values(id=uuid4(), name="Invalid"),
                "23502",
            )
            connection.rollback()


def test_postgres_returns_timezone_aware_timestamps(postgres_engine: Engine) -> None:
    with postgres_engine.connect() as connection:
        with connection.begin():
            user_id, ledger_id = _identity_pair(connection)
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=ledger_id, user_id=user_id, role="owner"
                )
            )
            timestamps = (
                connection.execute(
                    select(User.created_at, User.updated_at).where(User.id == user_id)
                ).one(),
                connection.execute(
                    select(Ledger.created_at, Ledger.updated_at).where(
                        Ledger.id == ledger_id
                    )
                ).one(),
                connection.execute(
                    select(LedgerMembership.created_at).where(
                        LedgerMembership.ledger_id == ledger_id,
                        LedgerMembership.user_id == user_id,
                    )
                ).one(),
            )
            assert all(
                value.tzinfo is not None and value.utcoffset() is not None
                for row in timestamps
                for value in row
            )
            connection.rollback()
