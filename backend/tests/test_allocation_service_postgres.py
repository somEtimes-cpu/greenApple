from datetime import UTC, datetime
from decimal import ROUND_UP, Decimal, Inexact, localcontext
from importlib import import_module
from typing import Any
from uuid import uuid4

import pytest
from allocation_support import (
    AllocationSetup,
    commit_replacement,
    configure_owner,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from sqlalchemy import event, insert, select, update
from transaction_support import ensure, private_transaction_failures

from app.models import AllocationSource, Category, Transaction, TransactionAllocation
from app.transactions.allocations_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationInput,
    AllocationStateConflict,
    AllocationTotalMismatch,
    AllocationTransactionContractError,
    InvalidAllocationInput,
)

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


def desired(
    setup: AllocationSetup,
    *amounts: str,
    actor: str = "a",
    indexes: tuple[int, ...] | None = None,
) -> tuple[AllocationInput, ...]:
    selected = indexes if indexes is not None else tuple(range(len(amounts)))
    return tuple(
        AllocationInput(
            category_id=setup.categories[actor][index],
            amount=Decimal(amount),
            source=AllocationSource.USER,
            confidence=None,
            user_confirmed=False,
        )
        for index, amount in zip(selected, amounts, strict=True)
    )


@private_transaction_failures
def test_exact_replacement_and_noop(allocation_setup: AllocationSetup) -> None:
    setup = allocation_setup
    before = snapshot_allocation_database(setup.scenario.engine)
    first = commit_replacement(setup, desired(setup, "282.1723", "400"))
    ensure(first.changed and len(first.allocations) == 2)
    ensure(
        tuple(row.category_id.int for row in first.allocations)
        == tuple(sorted(row.category_id.int for row in first.allocations))
    )
    statements: list[str] = []

    def dml(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if statement.startswith(("INSERT", "UPDATE", "DELETE")):
            statements.append(statement.split()[0])

    event.listen(setup.scenario.engine, "before_cursor_execute", dml)
    try:
        same = commit_replacement(
            setup, tuple(reversed(desired(setup, "282.1723", "400")))
        )
        ensure(
            not same.changed
            and same.allocations == first.allocations
            and not statements
        )
    finally:
        event.remove(setup.scenario.engine, "before_cursor_execute", dml)
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(TransactionAllocation)
            .where(TransactionAllocation.transaction_id == setup.parents["a"])
            .values(
                created_at=datetime(2001, 1, 1, tzinfo=UTC),
                updated_at=datetime(2002, 1, 1, tzinfo=UTC),
            )
        )
    changed = commit_replacement(setup, desired(setup, "382.1723", "300"))
    ensure(changed.changed)
    for old, new in zip(first.allocations, changed.allocations, strict=True):
        ensure(
            old.id == new.id
            and new.created_at.year == 2001
            and new.updated_at.year > 2002
        )
    omitted = commit_replacement(setup, desired(setup, "682.1723"))
    ensure(
        len(omitted.allocations) == 1
        and omitted.allocations[0].id in {r.id for r in changed.allocations}
    )
    restored = commit_replacement(setup, desired(setup, "282.1723", "400"))
    ensure({r.id for r in restored.allocations} != {r.id for r in first.allocations})
    after = snapshot_allocation_database(setup.scenario.engine)
    ensure(after.rows[:-1] == before.rows[:-1])


@pytest.mark.parametrize(
    "case", ["under", "over", "empty", "duplicate", "zero", "forged"]
)
@private_transaction_failures
def test_exact_balance_rejects_caller_set(
    allocation_setup: AllocationSetup, case: str
) -> None:
    setup = allocation_setup
    before = snapshot_allocation_database(setup.scenario.engine)
    exception: type[Exception] = AllocationTotalMismatch
    supplied = desired(setup, "682.1722" if case == "under" else "682.1724")
    if case == "empty":
        supplied = ()
    if case == "duplicate":
        supplied = desired(setup, "341.0861", "341.0862", indexes=(0, 0))
        exception = InvalidAllocationInput
    if case in {"zero", "forged"}:
        supplied = (
            AllocationInput.model_construct(
                category_id=setup.categories["a"][0],
                amount=Decimal("0") if case == "zero" else 682.1723,
                source=AllocationSource.USER,
                confidence=None,
                user_confirmed=False,
            ),
        )
        exception = InvalidAllocationInput
    with pytest.raises(exception):
        commit_replacement(setup, supplied)
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@private_transaction_failures
def test_exact_balance_zero_and_ambient_context(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    with localcontext() as context:
        context.prec = 2
        context.rounding = ROUND_UP
        context.traps[Inexact] = True
        full = commit_replacement(
            setup, desired(setup, "182.1723", "500", indexes=(0, 4))
        )
        ensure(full.changed)
    service = import_module("app.transactions.allocations")
    access = setup.access()
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        connection.execute(
            select(Transaction.id)
            .where(
                Transaction.id == setup.parents["a"],
                Transaction.ledger_id == access.ledger_id,
            )
            .with_for_update()
        )
        connection.execute(
            update(Transaction)
            .where(
                Transaction.id == setup.parents["a"],
                Transaction.ledger_id == access.ledger_id,
            )
            .values(amount=Decimal("0"))
        )
        zero = service.replace_allocations_in_transaction(
            access=access,
            connection=connection,
            transaction_id=setup.parents["a"],
            allocations=(),
        )
    ensure(zero.changed and not zero.allocations)


@pytest.mark.parametrize(
    "field", ["amount", "source", "confidence", "user_confirmed", "direction"]
)
@private_transaction_failures
def test_category_selection_and_retention(
    allocation_setup: AllocationSetup, field: str
) -> None:
    setup = allocation_setup
    selected = desired(setup, "682.1723", indexes=(2,))
    first = commit_replacement(setup, selected)
    with setup.scenario.engine.begin() as connection:
        connection.execute(
            update(Category)
            .where(Category.id == selected[0].category_id)
            .values(is_active=False)
        )
    unchanged = commit_replacement(setup, selected)
    ensure(not unchanged.changed and unchanged.allocations == first.allocations)
    before = snapshot_allocation_database(setup.scenario.engine)
    changes: dict[str, object] = {
        "amount": Decimal("682.1722"),
        "source": AllocationSource.MODEL,
        "confidence": Decimal("0.7312"),
        "user_confirmed": True,
    }
    service = import_module("app.transactions.allocations")
    access = setup.access()
    with (
        pytest.raises(AllocationCategoryIneligible),
        setup.scenario.engine.begin() as connection,
    ):
        configure_owner(connection)
        if field == "direction":
            connection.execute(
                select(Transaction.id)
                .where(Transaction.id == setup.parents["a"])
                .with_for_update()
            )
            connection.execute(
                update(Transaction)
                .where(Transaction.id == setup.parents["a"])
                .values(direction="inflow", transaction_kind="income")
            )
            supplied = selected
        else:
            supplied = (
                AllocationInput.model_validate(
                    {**selected[0].model_dump(), field: changes[field]}
                ),
            )
        service.replace_allocations_in_transaction(
            access=access,
            connection=connection,
            transaction_id=setup.parents["a"],
            allocations=supplied,
        )
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@pytest.mark.parametrize(
    "fault",
    [
        "ordinary_source",
        "wrong_name",
        "wrong_system",
        "wrong_scope",
        "inactive",
        "missing",
    ],
)
@private_transaction_failures
def test_selected_fallback_contract(
    allocation_setup: AllocationSetup, fault: str
) -> None:
    setup = allocation_setup
    source = AllocationSource.DEFAULT_UNCLASSIFIED
    selected = AllocationInput(
        category_id=setup.categories["a"][0 if fault == "ordinary_source" else 4],
        amount=Decimal("682.1723"),
        source=source,
        confidence=None,
        user_confirmed=False,
    )
    if fault == "missing":
        selected = AllocationInput(**{**selected.model_dump(), "category_id": uuid4()})
    elif fault != "ordinary_source":
        field, value = {
            "wrong_name": ("name", "Private malformed fallback"),
            "wrong_system": ("is_system", False),
            "wrong_scope": ("direction_scope", "outflow"),
            "inactive": ("is_active", False),
        }[fault]
        with setup.scenario.engine.begin() as connection:
            connection.execute(
                update(Category)
                .where(Category.id == selected.category_id)
                .values(**{field: value})
            )
    before = snapshot_allocation_database(setup.scenario.engine)
    with pytest.raises(
        AllocationCategoryNotFound if fault == "missing" else AllocationStateConflict
    ):
        commit_replacement(setup, (selected,))
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@pytest.mark.parametrize(
    "fault",
    [
        "closed",
        "inactive",
        "nested",
        "read_only",
        "isolation",
        "timezone",
        "lock_timeout",
        "statement_timeout",
        "autocommit",
        "logical_only",
    ],
)
@private_transaction_failures
def test_connection_contract_and_no_transaction_ownership(
    allocation_setup: AllocationSetup, fault: str
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    values = desired(setup, "682.1723")
    with setup.scenario.engine.connect() as connection:
        if fault == "closed":
            connection.close()
        elif fault == "autocommit":
            connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.begin()
        elif fault == "logical_only":
            connection.begin()
        elif fault != "inactive":
            connection.begin()
            if fault == "isolation":
                connection.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
            else:
                configure_owner(connection)
            statements = {
                "read_only": "SET TRANSACTION READ ONLY",
                "timezone": "SET LOCAL TIME ZONE 'America/Chicago'",
                "lock_timeout": "SET LOCAL lock_timeout='1s'",
                "statement_timeout": "SET LOCAL statement_timeout='1s'",
            }
            if fault in statements:
                connection.exec_driver_sql(statements[fault])
            if fault == "nested":
                connection.begin_nested()
        was_active = connection.in_transaction()
        events: list[str] = []
        callbacks = []
        for name in ("begin", "commit", "rollback"):

            def callback(conn: Any, name: str = name) -> None:
                events.append(name)

            event.listen(connection, name, callback)
            callbacks.append((name, callback))
        try:
            with pytest.raises(AllocationTransactionContractError):
                service.replace_allocations_in_transaction(
                    access=access,
                    connection=connection,
                    transaction_id=setup.parents["a"],
                    allocations=values,
                )
            ensure(connection.in_transaction() == was_active and not events)
        finally:
            for name, callback in callbacks:
                event.remove(connection, name, callback)


@private_transaction_failures
def test_valid_connection_is_not_reconfigured(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    commands: list[str] = []
    lifecycle: list[str] = []
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)

        def observe(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            many: bool,
        ) -> None:
            commands.append(statement.split()[0])

        callbacks = [
            (name, lambda conn, name=name: lifecycle.append(name))
            for name in ("begin", "commit", "rollback")
        ]
        event.listen(connection, "before_cursor_execute", observe)
        for name, callback in callbacks:
            event.listen(connection, name, callback)
        try:
            provisional = service.replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=setup.parents["a"],
                allocations=desired(setup, "682.1723"),
            )
            ensure(not lifecycle and "SET" not in commands and not connection.closed)
            ensure(not setup.ownership._ids)
        finally:
            event.remove(connection, "before_cursor_execute", observe)
            for name, callback in callbacks:
                event.remove(connection, name, callback)
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in provisional.allocations)
    )


@private_transaction_failures
def test_many_rows_and_overlarge_sum_are_context_independent(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    with setup.scenario.engine.connect() as connection, connection.begin():
        configure_owner(connection)
        extra = []
        for index in range(20):
            key = uuid4()
            connection.execute(
                insert(Category).values(
                    id=key,
                    ledger_id=access.ledger_id,
                    name=f"Private many-row category {index}",
                    direction_scope="both",
                )
            )
            extra.append(
                AllocationInput(
                    category_id=key,
                    amount=Decimal("0.0001"),
                    source=AllocationSource.USER,
                    confidence=None,
                    user_confirmed=False,
                )
            )
        supplied = (*extra, *desired(setup, "682.1703"))
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_UP
            context.traps[Inexact] = True
            result = service.replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=setup.parents["a"],
                allocations=supplied,
            )
        ensure(len(result.allocations) == 21)
        connection.rollback()
    before = snapshot_allocation_database(setup.scenario.engine)
    with localcontext() as context:
        context.prec = 2
        context.traps[Inexact] = True
        with pytest.raises(AllocationTotalMismatch):
            commit_replacement(
                setup, desired(setup, "999999999999999.9999", "999999999999999.9999")
            )
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@pytest.mark.parametrize(
    "kind,direction",
    [
        ("purchase", "outflow"),
        ("income", "inflow"),
        ("refund", "inflow"),
        ("reimbursement", "inflow"),
        ("transfer", "outflow"),
        ("transfer", "inflow"),
        ("adjustment", "outflow"),
        ("adjustment", "inflow"),
    ],
)
@pytest.mark.parametrize("status", ["confirmed", "voided"])
@private_transaction_failures
def test_scope_for_all_legal_kinds_and_statuses(
    allocation_setup: AllocationSetup, kind: str, direction: str, status: str
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    for index in (0, 2, 3):
        supplied = desired(setup, "682.1723", indexes=(index,))
        compatible = (
            index == 0
            or (index == 2 and direction == "outflow")
            or (index == 3 and direction == "inflow")
        )
        failed = False
        try:
            with setup.scenario.engine.connect() as connection, connection.begin():
                configure_owner(connection)
                connection.execute(
                    select(Transaction.id)
                    .where(
                        Transaction.id == setup.parents["a"],
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .with_for_update()
                )
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.id == setup.parents["a"],
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .values(direction=direction, transaction_kind=kind, status=status)
                )
                result = service.replace_allocations_in_transaction(
                    access=access,
                    connection=connection,
                    transaction_id=setup.parents["a"],
                    allocations=supplied,
                )
                ensure(len(result.allocations) == 1)
                connection.rollback()
        except AllocationCategoryIneligible:
            failed = True
        ensure(failed is not compatible)
