from typing import Any
from uuid import uuid4

import pytest
from allocation_support import (
    AllocationSetup,
    commit_replacement,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from sqlalchemy import delete, update
from test_allocation_schema_postgres import raw_allocation
from test_allocation_service_postgres import desired
from test_transaction_schema_postgres import rejected
from transaction_support import ensure, private_transaction_failures

from app.models import Category, Transaction, TransactionAllocation

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


def row_values(
    setup: AllocationSetup, actor: str = "a", *, index: int = 0
) -> dict[str, Any]:
    tenant = setup.pair.a if actor == "a" else setup.pair.b
    return dict(
        id=uuid4(),
        ledger_id=tenant.ledger_id,
        transaction_id=setup.parents[actor],
        category_id=setup.categories[actor][index],
        amount=desired(setup, "682.1723")[0].amount,
        source="user",
        confidence=None,
        user_confirmed=False,
    )


@pytest.mark.parametrize("target", ["transaction", "category"])
@pytest.mark.parametrize("operation", ["insert", "reference_update", "ledger_update"])
@pytest.mark.parametrize("actor", ["a", "b"])
@pytest.mark.parametrize("status", ["confirmed", "voided"])
@pytest.mark.parametrize("kind", ["active", "inactive", "system"])
@private_transaction_failures
def test_allocation_pair_fks_and_uniqueness(
    allocation_setup: AllocationSetup,
    target: str,
    operation: str,
    actor: str,
    status: str,
    kind: str,
) -> None:
    setup = allocation_setup
    other = "b" if actor == "a" else "a"
    index = 4 if kind == "system" else 0
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(Transaction)
            .where(Transaction.id.in_(setup.parents.values()))
            .values(status=status)
        )
        if kind == "inactive":
            connection.execute(
                update(Category)
                .where(
                    Category.id.in_(
                        [setup.categories[actor][index], setup.categories[other][index]]
                    )
                )
                .values(is_active=False)
            )
    before = snapshot_allocation_database(setup.scenario.engine)
    with setup.scenario.engine.connect() as connection, connection.begin():
        own = row_values(setup, actor, index=index)
        foreign = row_values(setup, other, index=index)
        row = raw_allocation(connection, own)
        changes = {target + "_id": foreign[target + "_id"]}
        if operation == "ledger_update":
            changes = {
                "ledger_id": foreign["ledger_id"],
                (
                    "category_id" if target == "transaction" else "transaction_id"
                ): foreign[
                    "category_id" if target == "transaction" else "transaction_id"
                ],
            }
        action = (
            (lambda: raw_allocation(connection, {**own, "id": uuid4(), **changes}))
            if operation == "insert"
            else (
                lambda: connection.execute(
                    update(TransactionAllocation)
                    .where(TransactionAllocation.id == row["id"])
                    .values(**changes)
                )
            )
        )
        rejected(
            connection,
            action,
            state="23503",
            constraint="fk_transaction_allocations_ledger_" + target,
        )
        connection.rollback()
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@private_transaction_failures
def test_allocation_duplicate_and_dangling_references(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    with setup.scenario.engine.connect() as connection, connection.begin():
        values = row_values(setup)
        raw_allocation(connection, values)
        rejected(
            connection,
            lambda: raw_allocation(connection, {**values, "id": uuid4()}),
            state="23505",
            constraint="ux_transaction_allocations_ledger_transaction_category",
        )
        for field in ("transaction", "category"):
            rejected(
                connection,
                lambda: raw_allocation(
                    connection, {**values, "id": uuid4(), field + "_id": uuid4()}
                ),
                state="23503",
                constraint="fk_transaction_allocations_ledger_" + field,
            )
        connection.rollback()


@pytest.mark.parametrize("target", ["transaction", "category"])
@pytest.mark.parametrize("operation", ["delete", "rekey", "ledger_move"])
@private_transaction_failures
def test_referenced_parent_cannot_erase_or_retarget(
    allocation_setup: AllocationSetup, target: str, operation: str
) -> None:
    setup = allocation_setup
    commit_replacement(setup, desired(setup, "682.1723"))
    before = snapshot_allocation_database(setup.scenario.engine)
    model = Transaction if target == "transaction" else Category
    key = setup.parents["a"] if target == "transaction" else setup.categories["a"][0]
    with setup.scenario.engine.connect() as connection, connection.begin():
        if target == "category":
            connection.execute(
                update(Category)
                .where(Category.id == key)
                .values(name="Private unique move target")
            )
        statement = (
            delete(model).where(model.id == key)
            if operation == "delete"
            else update(model)
            .where(model.id == key)
            .values(
                **(
                    {"id": uuid4()}
                    if operation == "rekey"
                    else {"ledger_id": setup.pair.b.ledger_id}
                )
            )
        )
        rejected(
            connection,
            lambda: connection.execute(statement),
            state="23503",
            constraint="fk_transaction_allocations_ledger_" + target,
        )
        connection.rollback()
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)
