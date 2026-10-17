"""Real migrated PostgreSQL boundaries; raw NUMERIC is not typed input fidelity."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal, Inexact, Rounded, localcontext
from importlib import import_module
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, Engine, create_engine, event, insert, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from transaction_support import ensure, private_transaction_failures

from app.db.base import Base

pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_target_schema_registered_and_migrated(postgres_engine: Engine) -> None:
    # This selected first RED requires no import from the future target modules.
    assert "monthly_targets" in Base.metadata.tables
    assert "monthly_targets" in inspect(postgres_engine).get_table_names()


def raw_target(connection: Connection, ledger_id: object, **changes: Any) -> Any:
    values = {
        "id": uuid4(),
        "ledger_id": ledger_id,
        "month": date(2026, 9, 1),
        "target_amount": Decimal("12.3400"),
        "currency": "USD",
        "notes": None,
        **changes,
    }
    return (
        connection.execute(
            text(
                "INSERT INTO monthly_targets "
                "(id, ledger_id, month, target_amount, currency, notes) "
                "VALUES (:id, :ledger_id, :month, :target_amount, :currency, :notes) "
                "RETURNING *"
            ),
            values,
        )
        .mappings()
        .one()
    )


def rejected(connection: Connection, action: Callable[[], object], state: str) -> None:
    found = None
    try:
        with connection.begin_nested():
            action()
    except DBAPIError as error:
        found = getattr(error.orig, "sqlstate", None)
    ensure(found == state)


@private_transaction_failures
def test_target_model_metadata_matches_migrated_columns(
    postgres_engine: Engine,
) -> None:
    model = import_module("app.models").MonthlyTarget
    expected = {
        "id",
        "ledger_id",
        "month",
        "target_amount",
        "currency",
        "notes",
        "created_at",
        "updated_at",
    }
    ensure(set(model.__table__.c.keys()) == expected)
    ensure(
        {column.name for column in model.__table__.c if column.nullable} == {"notes"}
    )
    with postgres_engine.connect() as connection:
        ensure(
            not compare_metadata(MigrationContext.configure(connection), Base.metadata)
        )
        fields = inspect(connection).get_columns("monthly_targets")
        ensure({field["name"] for field in fields} == expected)
        foreign = connection.execute(
            text(
                "SELECT condeferrable, condeferred, confdeltype, confupdtype "
                "FROM pg_constraint WHERE conrelid='monthly_targets'::regclass "
                "AND contype='f'"
            )
        ).all()
        ensure([tuple(row) for row in foreign] == [(False, False, "a", "a")])


@pytest.mark.parametrize("mode", ["orm", "core"])
@private_transaction_failures
def test_target_model_constraints_and_exact_binding(
    postgres_engine: Engine, mode: str
) -> None:
    model = import_module("app.models").MonthlyTarget
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        with localcontext() as context:
            context.prec = 2
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            for month, amount in (
                (1, "0"),
                (2, "0.0001"),
                (3, "999999999999999.9999"),
                (4, "1.00000"),
            ):
                values = {
                    "ledger_id": ledger_id,
                    "month": date(2026, month, 1),
                    "currency": "USD",
                    "target_amount": Decimal(amount),
                }
                if mode == "orm":
                    row = model(**values)
                    session.add(row)
                    session.flush()
                    session.expire(row)
                    stored = row.target_amount
                else:
                    stored = session.scalar(
                        insert(model).values(**values).returning(model.target_amount)
                    )
                ensure(stored == Decimal(amount))
                ensure(isinstance(stored, Decimal) and stored.as_tuple().exponent == -4)
        session.rollback()


@pytest.mark.parametrize("mode", ["orm", "core"])
@pytest.mark.parametrize(
    "case",
    [
        "integer",
        "bool",
        "float",
        "string",
        "negative",
        "overprecision",
        "overflow",
        "nan",
        "infinity",
    ],
)
@private_transaction_failures
def test_target_invalid_typed_money_never_reaches_driver(
    postgres_engine: Engine, mode: str, case: str
) -> None:
    model = import_module("app.models").MonthlyTarget
    value = {
        "integer": 1,
        "bool": True,
        "float": 1.2,
        "string": "1",
        "negative": Decimal("-1"),
        "overprecision": Decimal("1.00001"),
        "overflow": Decimal("1000000000000000"),
        "nan": Decimal("NaN"),
        "infinity": Decimal("Infinity"),
    }[case]
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        inserts = [0]

        def before(
            connection: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if statement.lstrip().upper().startswith("INSERT INTO MONTHLY_TARGETS"):
                inserts[0] += 1

        event.listen(postgres_engine, "before_cursor_execute", before)
        failed = False
        try:
            with session.begin_nested():
                try:
                    values = {
                        "ledger_id": ledger_id,
                        "month": date(2026, 9, 1),
                        "currency": "USD",
                        "target_amount": value,
                    }
                    if mode == "orm":
                        session.add(model(**values))
                        session.flush()
                    else:
                        session.execute(insert(model).values(**values))
                except StatementError as error:
                    failed = isinstance(error.orig, ValueError)
                    raise
        except StatementError:
            pass
        finally:
            event.remove(postgres_engine, "before_cursor_execute", before)
        ensure(failed and inserts == [0])
        session.rollback()


@private_transaction_failures
def test_target_raw_numeric_rounding_is_distinct_from_typed_binding(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        connection = session.connection()
        for amount, state in (
            ("-1", "23514"),
            ("NaN", "23514"),
            ("Infinity", "22003"),
            ("-Infinity", "22003"),
            ("1000000000000000", "22003"),
        ):
            rejected(
                connection,
                lambda: raw_target(
                    connection, ledger_id, target_amount=Decimal(amount)
                ),
                state,
            )
        for month, amount, expected in (
            (1, "12.34561", "12.3456"),
            (2, "-0.00001", "0.0000"),
        ):
            row = raw_target(
                connection,
                ledger_id,
                month=date(2026, month, 1),
                target_amount=Decimal(amount),
            )
            ensure(row["target_amount"] == Decimal(expected))
        session.rollback()


@pytest.mark.parametrize(
    "case",
    [
        "day",
        "early",
        "late",
        "short_currency",
        "lowercase",
        "unicode",
        "long_currency",
        "blank_notes",
        "long_notes",
        "foreign_ledger",
        "null_amount",
        "null_month",
        "null_currency",
    ],
)
@private_transaction_failures
def test_target_database_structural_boundaries(
    postgres_engine: Engine, case: str
) -> None:
    cases: dict[str, tuple[dict[str, object], str]] = {
        "day": ({"month": date(2026, 9, 2)}, "23514"),
        "early": ({"month": "0001-01-01 BC"}, "23514"),
        "late": ({"month": "10000-01-01"}, "23514"),
        "short_currency": ({"currency": "US"}, "23514"),
        "lowercase": ({"currency": "usd"}, "23514"),
        "unicode": ({"currency": "ＵSD"}, "23514"),
        "long_currency": ({"currency": "USDX"}, "22001"),
        "blank_notes": ({"notes": " "}, "23514"),
        "long_notes": ({"notes": "𐐀" * 501}, "23514"),
        "foreign_ledger": ({"ledger_id": uuid4()}, "23503"),
        "null_amount": ({"target_amount": None}, "23502"),
        "null_month": ({"month": None}, "23502"),
        "null_currency": ({"currency": None}, "23502"),
    }
    changes, state = cases[case]
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        connection = session.connection()
        rejected(
            connection,
            lambda: raw_target(connection, **{"ledger_id": ledger_id, **changes}),
            state,
        )
        session.rollback()


@private_transaction_failures
def test_target_unique_identity_and_ledger_delete_are_immediate(
    postgres_engine: Engine,
) -> None:
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        _, other_id = owner(session)
        connection = session.connection()
        row = raw_target(connection, ledger_id, notes="𐐀" * 500)
        ensure(
            row["created_at"].utcoffset() is not None
            and row["updated_at"].utcoffset() is not None
        )
        found = None
        try:
            with connection.begin_nested():
                raw_target(connection, ledger_id)
        except DBAPIError as error:
            found = (
                getattr(error.orig, "sqlstate", None),
                getattr(getattr(error.orig, "diag", None), "constraint_name", None),
            )
        ensure(found == ("23505", "uq_monthly_targets_ledger_month_currency"))
        raw_target(connection, other_id)
        raw_target(connection, ledger_id, currency="EUR")
        raw_target(connection, ledger_id, month=date(2026, 10, 1))
        raw_target(connection, ledger_id, month=date(1, 1, 1))
        raw_target(connection, ledger_id, month=date(9999, 12, 1))
        connection.execute(
            text("DELETE FROM ledger_memberships WHERE ledger_id=:id"),
            {"id": ledger_id},
        )
        rejected(
            connection,
            lambda: connection.execute(
                text("DELETE FROM ledgers WHERE id=:id"), {"id": ledger_id}
            ),
            "23503",
        )
        session.rollback()


@private_transaction_failures
def test_target_timestamps_use_database_statement_time(postgres_engine: Engine) -> None:
    with Session(postgres_engine) as session, session.begin():
        _, ledger_id = owner(session)
        connection = session.connection()
        row = connection.execute(
            text(
                "INSERT INTO monthly_targets "
                "(id,ledger_id,month,currency,target_amount) "
                "VALUES (:id,:ledger,:month,'USD',0) "
                "RETURNING created_at=statement_timestamp(), "
                "updated_at=statement_timestamp()"
            ),
            {"id": uuid4(), "ledger": ledger_id, "month": date(2026, 9, 1)},
        ).one()
        ensure(tuple(row) == (True, True))
        session.rollback()


@private_transaction_failures
def test_target_sqlite_metadata_portability_smoke() -> None:
    model = import_module("app.models").MonthlyTarget
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def foreign_keys(driver: Any, record: Any) -> None:
        driver.execute("PRAGMA foreign_keys=ON")

    try:
        Base.metadata.create_all(engine)
        with engine.begin() as connection, pytest.raises(IntegrityError):
            connection.execute(
                insert(model).values(
                    ledger_id=uuid4(),
                    month=date(2026, 9, 1),
                    currency="USD",
                    target_amount=Decimal("0"),
                )
            )
    finally:
        engine.dispose()
