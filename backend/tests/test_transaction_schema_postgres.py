from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, event, insert, select, text
from sqlalchemy.exc import DBAPIError, StatementError
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario
from transaction_support import ensure, private_transaction_failures

from app.db.base import Base

pytest_plugins = ["transaction_support"]


@dataclass(repr=False)
class SchemaSetup:
    scenario: TenantScenario
    pair: TenantPair

    def __repr__(self) -> str:
        return "<private transaction schema setup>"


@pytest.fixture
def transaction_setup(
    tenant_scenario: Callable[[], AbstractContextManager[TenantScenario]],
) -> Iterator[SchemaSetup]:
    with tenant_scenario() as scenario:
        yield SchemaSetup(scenario, scenario.commit_pair())


def values(setup: SchemaSetup, **changes: Any) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "ledger_id": setup.pair.a.ledger_id,
        "created_by_user_id": setup.pair.a.user_id,
        "direction": "outflow",
        "transaction_kind": "purchase",
        "amount": Decimal("682.1723"),
        "currency": "USD",
        "occurred_on": date(2026, 1, 2),
        **changes,
    }


def raw_insert(connection: Connection, setup: SchemaSetup, **changes: Any) -> Any:
    data = values(setup, **changes)
    columns = ", ".join(data)
    parameters = ", ".join(":" + field for field in data)
    return (
        connection.execute(
            text(
                f"INSERT INTO transactions ({columns}) "
                f"VALUES ({parameters}) RETURNING *"
            ),
            data,
        )
        .mappings()
        .one()
    )


def rejected(
    connection: Connection,
    action: Callable[[], object],
    *,
    state: str,
    constraint: str | None = None,
) -> None:
    found: tuple[str | None, str | None] | None = None
    try:
        with connection.begin_nested():
            action()
    except DBAPIError as error:
        found = (
            getattr(error.orig, "sqlstate", None),
            getattr(getattr(error.orig, "diag", None), "constraint_name", None),
        )
    ensure(found is not None and found[0] == state)
    if constraint is not None:
        ensure(found is not None and found[1] == constraint)


@private_transaction_failures
def test_full_head_metadata_parity(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection:
        ensure(
            not compare_metadata(MigrationContext.configure(connection), Base.metadata)
        )
        definitions = connection.execute(
            text(
                "SELECT pg_get_constraintdef(oid), condeferrable, condeferred "
                "FROM pg_constraint "
                "WHERE conname='fk_transactions_ledger_payment_method'"
            )
        ).one()
        ensure("FOREIGN KEY (ledger_id, payment_method_id)" in definitions[0])
        ensure("REFERENCES payment_methods(ledger_id, id)" in definitions[0])
        ensure(not definitions[1] and not definitions[2])


@pytest.mark.parametrize("direction", ["inflow", "outflow"])
@pytest.mark.parametrize(
    "kind", ["purchase", "income", "refund", "reimbursement", "transfer", "adjustment"]
)
@pytest.mark.parametrize("status", ["confirmed", "voided"])
@private_transaction_failures
def test_direction_kind_status_matrix(
    transaction_setup: SchemaSetup, direction: str, kind: str, status: str
) -> None:
    allowed = (
        (kind == "purchase" and direction == "outflow")
        or (kind in {"income", "refund", "reimbursement"} and direction == "inflow")
        or kind in {"transfer", "adjustment"}
    )
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():

        def action() -> Any:
            return raw_insert(
                connection,
                transaction_setup,
                direction=direction,
                transaction_kind=kind,
                status=status,
            )

        if allowed:
            row = action()
            ensure(row["direction"] == direction and row["status"] == status)
            ensure(
                raw_insert(
                    connection,
                    transaction_setup,
                    direction=direction,
                    transaction_kind=kind,
                    status=status,
                    amount=Decimal("0"),
                )["amount"]
                == Decimal("0.0000")
            )
        else:
            rejected(
                connection,
                action,
                state="23514",
                constraint="ck_transactions_direction_kind",
            )
        connection.rollback()


@private_transaction_failures
def test_text_and_required_fields(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        row = raw_insert(connection, transaction_setup)
        ensure(row["status"] == "confirmed")
        ensure(
            raw_insert(connection, transaction_setup, created_by_user_id=None)[
                "created_by_user_id"
            ]
            is None
        )
        for field in (
            "id",
            "ledger_id",
            "direction",
            "transaction_kind",
            "amount",
            "currency",
            "occurred_on",
            "status",
            "created_at",
            "updated_at",
        ):
            rejected(
                connection,
                lambda: raw_insert(connection, transaction_setup, **{field: None}),
                state="23502",
            )
        for field, constraint in (
            ("direction", "ck_transactions_direction"),
            ("transaction_kind", "ck_transactions_kind"),
            ("status", "ck_transactions_status"),
        ):
            for invalid in ("unknown", "VOID", "void"):
                rejected(
                    connection,
                    lambda: raw_insert(
                        connection, transaction_setup, **{field: invalid}
                    ),
                    state="23514",
                )
        for field in ("merchant_display_name", "source_name", "notes"):
            raw_insert(connection, transaction_setup, **{field: None})
            rejected(
                connection,
                lambda: raw_insert(connection, transaction_setup, **{field: " "}),
                state="23514",
            )
        raw_insert(
            connection,
            transaction_setup,
            merchant_display_name="M" * 255,
            source_name="S" * 255,
            notes="private\n" * 500,
        )
        for field in ("merchant_display_name", "source_name"):
            rejected(
                connection,
                lambda: raw_insert(connection, transaction_setup, **{field: "X" * 256}),
                state="22001",
            )
        connection.rollback()


@pytest.mark.parametrize("mode", ["orm", "core"])
@private_transaction_failures
def test_typed_money_round_trip(transaction_setup: SchemaSetup, mode: str) -> None:
    from app.models import Transaction

    with localcontext() as context:
        context.prec = 2
        with Session(transaction_setup.scenario.engine) as session, session.begin():
            session.execute(text("SET LOCAL TIME ZONE 'UTC'"))
            for raw in ("0", "0.0001", "999999999999999.999900"):
                data = values(transaction_setup, amount=Decimal(raw))
                result: Decimal | None
                if mode == "orm":
                    item = Transaction(**data)
                    session.add(item)
                    session.flush()
                    session.expire(item)
                    result = item.amount
                else:
                    session.execute(insert(Transaction).values(**data))
                    result = session.scalar(
                        select(Transaction.amount).where(Transaction.id == data["id"])
                    )
                ensure(result == Decimal(raw))
                ensure(isinstance(result, Decimal) and result.as_tuple().exponent == -4)
            session.rollback()


@pytest.mark.parametrize(
    "case", ["float", "excess_scale", "integer", "negative", "nan"]
)
@pytest.mark.parametrize("mode", ["orm", "core"])
@private_transaction_failures
def test_typed_invalid_binds_never_reach_driver(
    transaction_setup: SchemaSetup, case: str, mode: str
) -> None:
    from app.models import Transaction

    value = {
        "float": 682.1723,
        "excess_scale": Decimal("682.17231"),
        "integer": 4,
        "negative": Decimal("-1"),
        "nan": Decimal("NaN"),
    }[case]
    inserts = 0

    def count(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        nonlocal inserts
        if statement.lstrip().upper().startswith("INSERT"):
            inserts += 1

    engine = transaction_setup.scenario.engine
    event.listen(engine, "before_cursor_execute", count)
    failed = False
    try:
        with Session(engine) as session:
            try:
                data = values(transaction_setup, amount=value)
                if mode == "orm":
                    session.add(Transaction(**data))
                    session.flush()
                else:
                    session.execute(insert(Transaction).values(**data))
            except StatementError as error:
                failed = isinstance(error.orig, ValueError)
            finally:
                session.rollback()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    ensure(failed and inserts == 0)


@private_transaction_failures
def test_raw_numeric_storage_boundary(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        for value, state in (
            ("-1", "23514"),
            ("NaN", "23514"),
            ("Infinity", "22003"),
            ("-Infinity", "22003"),
            ("1000000000000000", "22003"),
        ):
            rejected(
                connection,
                lambda: raw_insert(
                    connection, transaction_setup, amount=Decimal(value)
                ),
                state=state,
            )
        for raw, stored in (("682.17231", "682.1723"), ("-0.00001", "0.0000")):
            row = raw_insert(connection, transaction_setup, amount=Decimal(raw))
            ensure(row["amount"] == Decimal(stored))
        connection.rollback()


@private_transaction_failures
def test_currency_char_coercion(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        ensure(
            connection.execute(
                text(
                    "SELECT char_length(CAST('US' AS CHAR(3))), "
                    "octet_length(CAST('US' AS CHAR(3)))"
                )
            ).one()
            == (2, 3)
        )
        for value in ("US", "usd", "U1D", "   ", "ＵSD"):
            rejected(
                connection,
                lambda: raw_insert(connection, transaction_setup, currency=value),
                state="23514",
                constraint="ck_transactions_currency_shape",
            )
        rejected(
            connection,
            lambda: raw_insert(connection, transaction_setup, currency="USDX"),
            state="22001",
        )
        for value, expected in (
            ("USD", "USD"),
            ("USD ", "USD"),
            ("USD    ", "USD"),
            ("ZZZ", "ZZZ"),
        ):
            ensure(
                raw_insert(connection, transaction_setup, currency=value)["currency"]
                == expected
            )
        row = raw_insert(connection, transaction_setup)
        ensure(
            connection.execute(
                text(
                    "UPDATE transactions SET currency=CAST(:value AS CHAR(3)) "
                    "WHERE id=:id RETURNING currency"
                ),
                {"value": "USDX", "id": row["id"]},
            ).scalar_one()
            == "USD"
        )
        connection.rollback()


@private_transaction_failures
def test_occurrence_and_void_storage(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        day = date(2026, 1, 2)
        instant = datetime(2026, 1, 2, 23, 45, tzinfo=timezone(timedelta(hours=-6)))
        row = raw_insert(
            connection,
            transaction_setup,
            occurred_on=day,
            occurred_at=instant,
            merchant_display_name="Private merchant",
            source_name="Private payer",
            notes="Private history",
        )
        ensure(
            row["occurred_on"] == day and row["occurred_at"] == instant.astimezone(UTC)
        )
        for field in ("occurred_at", "created_at", "updated_at"):
            ensure(row[field].utcoffset() is not None)
        ensure(row["created_at"] != instant)
        updated = (
            connection.execute(
                text(
                    "UPDATE transactions SET status='voided', updated_at=:time "
                    "WHERE id=:id RETURNING *"
                ),
                {"time": datetime.now(UTC) + timedelta(seconds=1), "id": row["id"]},
            )
            .mappings()
            .one()
        )
        ensure(
            all(
                updated[field] == value
                for field, value in row.items()
                if field not in {"status", "updated_at"}
            )
        )
        ensure(
            updated["status"] == "voided" and updated["updated_at"] > row["updated_at"]
        )
        ensure(raw_insert(connection, transaction_setup)["occurred_at"] is None)
        connection.rollback()
