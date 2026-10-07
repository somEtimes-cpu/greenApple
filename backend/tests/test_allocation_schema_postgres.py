from decimal import Decimal
from importlib import import_module
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Connection, event, insert, select, text
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session
from test_transaction_schema_postgres import SchemaSetup, raw_insert, rejected
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import ensure, private_transaction_failures

from app.models import Category

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


def allocation_values(connection: Connection, setup: SchemaSetup) -> dict[str, Any]:
    parent = raw_insert(connection, setup)
    category = uuid4()
    connection.execute(
        insert(Category).values(
            id=category,
            ledger_id=setup.pair.a.ledger_id,
            name="Private allocation category",
            direction_scope="both",
        )
    )
    return dict(
        id=uuid4(),
        ledger_id=setup.pair.a.ledger_id,
        transaction_id=parent["id"],
        category_id=category,
        amount=Decimal("682.1723"),
        source="user",
        confidence=None,
        user_confirmed=False,
    )


def raw_allocation(connection: Connection, values: dict[str, Any]) -> Any:
    columns = ", ".join(values)
    parameters = ", ".join(":" + field for field in values)
    return (
        connection.execute(
            text(
                f"INSERT INTO transaction_allocations ({columns}) "
                f"VALUES ({parameters}) RETURNING *"
            ),
            values,
        )
        .mappings()
        .one()
    )


@pytest.mark.parametrize("mode", ["orm", "core"])
@private_transaction_failures
def test_allocation_money_boundaries(transaction_setup: SchemaSetup, mode: str) -> None:
    model = import_module("app.models").TransactionAllocation
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        values = allocation_values(connection, transaction_setup)
        for amount in (
            Decimal("0.0001"),
            Decimal("999999999999999.9999"),
            Decimal("682.1723000"),
        ):
            with connection.begin_nested():
                if mode == "core":
                    key = connection.scalar(
                        insert(model)
                        .values(**{**values, "amount": amount})
                        .returning(model.id)
                    )
                else:
                    with Session(
                        connection, join_transaction_mode="create_savepoint"
                    ) as session:
                        row = model(**{**values, "amount": amount})
                        session.add(row)
                        session.commit()
                        key = row.id
                stored = (
                    connection.execute(select(model).where(model.id == key))
                    .mappings()
                    .one()
                )
                ensure(stored["amount"] == amount)
                ensure(stored["created_at"].utcoffset() is not None)
                connection.execute(model.__table__.delete().where(model.id == key))
        calls = [0]

        def count(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            many: bool,
        ) -> None:
            if statement.startswith("INSERT INTO transaction_allocations"):
                calls[0] += 1

        event.listen(connection, "before_cursor_execute", count)
        try:
            for invalid in (
                1.5,
                1,
                True,
                "1",
                Decimal("NaN"),
                Decimal("Infinity"),
                Decimal("1.00001"),
            ):
                with pytest.raises(StatementError), connection.begin_nested():
                    connection.execute(
                        insert(model).values(**{**values, "amount": invalid})
                    )
            ensure(calls[0] == 0)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        connection.rollback()


@private_transaction_failures
def test_allocation_raw_boundaries(transaction_setup: SchemaSetup) -> None:
    with transaction_setup.scenario.engine.connect() as connection, connection.begin():
        values = allocation_values(connection, transaction_setup)
        for amount, state in (
            (Decimal("0"), "23514"),
            (Decimal("-1"), "23514"),
            (Decimal("NaN"), "23514"),
            (Decimal("Infinity"), "22003"),
            (Decimal("1e20"), "22003"),
            (Decimal("0.00001"), "23514"),
        ):
            rejected(
                connection,
                lambda: raw_allocation(connection, {**values, "amount": amount}),
                state=state,
            )
        for source in ("default_unknown", "USER", "unknown"):
            rejected(
                connection,
                lambda: raw_allocation(connection, {**values, "source": source}),
                state="23514",
                constraint="ck_transaction_allocations_source",
            )
        for confidence in (Decimal("NaN"), Decimal("-0.0001"), Decimal("1.0001")):
            rejected(
                connection,
                lambda: raw_allocation(
                    connection, {**values, "confidence": confidence}
                ),
                state="23514",
                constraint="ck_transaction_allocations_confidence_bounds",
            )
        for field in (*values.keys(), "created_at", "updated_at"):
            if field != "confidence":
                rejected(
                    connection,
                    lambda: raw_allocation(connection, {**values, field: None}),
                    state="23502",
                )
        row = raw_allocation(
            connection,
            {**values, "amount": Decimal("1.00005"), "confidence": Decimal("0.73125")},
        )
        ensure(
            row["amount"] == Decimal("1.0001")
            and row["confidence"] == Decimal("0.7313")
        )
        connection.rollback()
