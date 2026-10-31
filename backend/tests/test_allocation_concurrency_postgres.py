from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from threading import Event
from time import monotonic
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from allocation_support import (
    AllocationSetup,
    configure_owner,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from fastapi import FastAPI
from sqlalchemy import Connection, delete, event, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from tenant_support import auth_headers
from test_allocation_composition_postgres import aggregate
from test_allocation_relationships_postgres import row_values
from test_allocation_schema_postgres import raw_allocation
from test_allocation_service_postgres import desired
from test_category_http import path
from transaction_support import ensure, private_transaction_failures

from app.auth.ledger import LedgerAccess
from app.models import Category, Transaction, TransactionAllocation
from app.transactions.allocations import replace_allocations_in_transaction
from app.transactions.allocations_contracts import (
    AllocationCategoryIneligible,
    AllocationInput,
    AllocationTotalMismatch,
)

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


def blocked(setup: AllocationSetup, pid: int, holder: int, future: Future[Any]) -> bool:
    # An independent observer proves an actual server wait, not worker scheduling.
    deadline = monotonic() + 3
    with setup.scenario.engine.connect() as observer:
        while monotonic() < deadline:
            if holder in observer.scalar(
                text("SELECT pg_blocking_pids(:pid)"), {"pid": pid}
            ):
                return True
            if future.done():
                return False
    return False


def retain_after_commit(
    setup: AllocationSetup, result: Any, previous: set[UUID]
) -> None:
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in result.allocations if row.id not in previous)
    )


def assert_acquisition_order(
    traces: list[list[UUID]], expected: tuple[UUID, ...]
) -> None:
    ensure(all(tuple(trace) == expected for trace in traces))


def replacement_worker(
    setup: AllocationSetup,
    access: LedgerAccess,
    inputs: tuple[AllocationInput, ...],
    ready: Event,
    pids: list[int],
    *,
    edit: dict[str, Any] | None = None,
    preceding_parent: UUID | None = None,
) -> str:
    try:
        with setup.scenario.engine.begin() as connection:
            configure_owner(connection)
            pids.append(connection.scalar(text("SELECT pg_backend_pid()")))
            ready.set()
            if preceding_parent is not None:
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.id == preceding_parent,
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .values(notes="Private preceding waiter edit")
                )
            if edit is not None:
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
                    .values(**edit)
                )
            previous = set(
                connection.scalars(
                    select(TransactionAllocation.id).where(
                        TransactionAllocation.transaction_id == setup.parents["a"],
                        TransactionAllocation.ledger_id == access.ledger_id,
                    )
                )
            )
            result = replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=setup.parents["a"],
                allocations=inputs,
            )
        retain_after_commit(setup, result, previous)
        return "committed"
    except AllocationTotalMismatch:
        return "total"
    except AllocationCategoryIneligible:
        return "category"


@private_transaction_failures
def test_same_parent_replacements_serialize(allocation_setup: AllocationSetup) -> None:
    setup = allocation_setup
    access = setup.access()
    other_access = setup.access("b")
    with (
        setup.scenario.engine.connect() as holder,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        root = holder.begin()
        ready = Event()
        pids: list[int] = []
        future = None
        try:
            configure_owner(holder)
            pid = holder.scalar(text("SELECT pg_backend_pid()"))
            first = replace_allocations_in_transaction(
                access=access,
                connection=holder,
                transaction_id=setup.parents["a"],
                allocations=desired(setup, "282.1723", "400"),
            )
            old = aggregate(setup)
            future = pool.submit(
                replacement_worker,
                setup,
                access,
                desired(setup, "682.1723", indexes=(1,)),
                ready,
                pids,
            )
            ensure(ready.wait(3) and blocked(setup, pids[0], pid, future))
            # No ledger/global lock: an unrelated ledger makes real progress.
            unrelated = replace(setup, parents={"a": setup.parents["b"]})
            ensure(
                replacement_worker(
                    unrelated,
                    other_access,
                    desired(setup, "682.1723", actor="b"),
                    Event(),
                    [],
                )
                == "committed"
            )
            ensure(aggregate(setup) == old)
            root.commit()
            retain_after_commit(setup, first, set())
            ensure(future.result(timeout=12) == "committed")
            with setup.scenario.engine.connect() as observer:
                rows = list(
                    observer.execute(
                        select(TransactionAllocation).where(
                            TransactionAllocation.transaction_id == setup.parents["a"]
                        )
                    ).mappings()
                )
            ensure(
                len(rows) == 1
                and rows[0]["category_id"] == setup.categories["a"][1]
                and aggregate(setup) == (Decimal("682.1723"), Decimal("682.1723"), 1)
            )
        finally:
            if root.is_active:
                root.rollback()
            if future is not None:
                future.result(timeout=12)


@pytest.mark.parametrize("change", ["amount", "direction"])
@pytest.mark.parametrize("order", ["edit_first", "replacement_first"])
@private_transaction_failures
def test_amount_direction_edit_and_replacement_serialize(
    allocation_setup: AllocationSetup, change: str, order: str
) -> None:
    setup = allocation_setup
    access = setup.access()
    with setup.scenario.engine.connect() as observer:
        values = dict(
            observer.execute(
                select(Transaction).where(Transaction.id == setup.parents["a"])
            )
            .mappings()
            .one()
        )
    preceding = setup.facts.commit_transaction(
        **{
            key: value
            for key, value in values.items()
            if key
            not in (
                "id",
                "created_at",
                "updated_at",
                "created_from_proposal_id",
                "merchant_id",
            )
        }
    )
    edits: dict[str, Any] = (
        {"amount": Decimal("782.1723")}
        if change == "amount"
        else {"direction": "inflow", "transaction_kind": "income"}
    )
    old_inputs = desired(setup, "682.1723", indexes=(2,))
    new_inputs = (
        desired(setup, "782.1723")
        if change == "amount"
        else desired(setup, "682.1723", indexes=(3,))
    )
    with (
        setup.scenario.engine.connect() as holder,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        root = holder.begin()
        ready = Event()
        pids: list[int] = []
        future = None
        try:
            configure_owner(holder)
            pid = holder.scalar(text("SELECT pg_backend_pid()"))
            if order == "edit_first":
                holder.execute(
                    select(Transaction.id)
                    .where(
                        Transaction.id == setup.parents["a"],
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .with_for_update()
                )
                holder.execute(
                    update(Transaction)
                    .where(
                        Transaction.id == setup.parents["a"],
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .values(**edits)
                )
            first = replace_allocations_in_transaction(
                access=access,
                connection=holder,
                transaction_id=setup.parents["a"],
                allocations=new_inputs if order == "edit_first" else old_inputs,
            )
            future = pool.submit(
                replacement_worker,
                setup,
                access,
                old_inputs if order == "edit_first" else new_inputs,
                ready,
                pids,
                edit=None if order == "edit_first" else edits,
                preceding_parent=preceding if order == "edit_first" else None,
            )
            ensure(ready.wait(3) and blocked(setup, pids[0], pid, future))
            root.commit()
            retain_after_commit(setup, first, set())
            committed = snapshot_allocation_database(setup.scenario.engine)
            expected = (
                ("total" if change == "amount" else "category")
                if order == "edit_first"
                else "committed"
            )
            ensure(future.result(timeout=12) == expected)
            if order == "edit_first":
                ensure(snapshot_allocation_database(setup.scenario.engine) == committed)
            expected_amount = (
                Decimal("782.1723") if change == "amount" else Decimal("682.1723")
            )
            ensure(aggregate(setup) == (expected_amount, expected_amount, 1))
        finally:
            if root.is_active:
                root.rollback()
            if future is not None:
                future.result(timeout=12)


@pytest.mark.parametrize("permutation", ["forward", "reverse"])
@private_transaction_failures
def test_category_locks_follow_uuid_order_for_opposite_inputs(
    allocation_setup: AllocationSetup, permutation: str
) -> None:
    setup = allocation_setup
    access = setup.access()
    with setup.scenario.engine.connect() as observer:
        values = dict(
            observer.execute(
                select(Transaction).where(Transaction.id == setup.parents["a"])
            )
            .mappings()
            .one()
        )
    second = setup.facts.commit_transaction(
        **{
            key: value
            for key, value in values.items()
            if key
            not in (
                "id",
                "created_at",
                "updated_at",
                "created_from_proposal_id",
                "merchant_id",
            )
        }
    )
    expected = tuple(sorted(setup.categories["a"][:2], key=lambda key: key.int))
    release = Event()
    gates = [Event(), Event()]
    traces: list[list[UUID]] = [[], []]
    supplied = desired(setup, "282.1723", "400")
    supplied = tuple(sorted(supplied, key=lambda row: row.category_id.int))
    if permutation == "reverse":
        supplied = tuple(reversed(supplied))

    def work(index: int) -> None:
        target = setup.parents["a"] if index == 0 else second

        def acquired(
            conn: Any,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            many: bool,
        ) -> None:
            if "FROM categories" not in statement or "FOR SHARE" not in statement:
                return
            # Consume execution parameters only here; retain minimal UUID order.
            keys = [
                value
                for mapping in context.compiled_parameters
                for value in mapping.values()
                if value in expected
            ]
            ensure(len(keys) == 1)
            traces[index].append(keys[0])
            if keys[0] == expected[0]:
                gates[index].set()
                ensure(release.wait(3))

        with setup.scenario.engine.begin() as connection:
            configure_owner(connection)
            event.listen(connection, "after_cursor_execute", acquired)
            try:
                result = replace_allocations_in_transaction(
                    access=access,
                    connection=connection,
                    transaction_id=target,
                    allocations=supplied if index == 0 else tuple(reversed(supplied)),
                )
            finally:
                event.remove(connection, "after_cursor_execute", acquired)
        retain_after_commit(setup, result, set())

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(work, index) for index in range(2)]
        try:
            ensure(all(gate.wait(3) for gate in gates))
        finally:
            release.set()
            for future in futures:
                future.result(timeout=12)
    assert_acquisition_order(traces, expected)
    for target in (setup.parents["a"], second):
        ensure(
            aggregate(replace(setup, parents={"a": target}))
            == (Decimal("682.1723"), Decimal("682.1723"), 2)
        )


@pytest.mark.parametrize("order", ["deactivate_first", "selection_first"])
@private_transaction_failures
def test_category_deactivation_and_selection_serialize(
    allocation_setup: AllocationSetup, order: str
) -> None:
    setup = allocation_setup
    access = setup.access()
    ready, release, pids = Event(), Event(), []
    api_engine = cast(FastAPI, setup.client.app).state.provisioning_engine
    url = path(setup.pair.a.ledger_id, setup.categories["a"][0])
    headers = auth_headers(setup.token_for(subject=setup.pair.a.subject))

    def api_gate(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if order == "deactivate_first" and statement.startswith("UPDATE categories"):
            pids.append(conn.scalar(text("SELECT pg_backend_pid()")))
            ready.set()
            ensure(release.wait(3))
        elif (
            order == "selection_first"
            and "FROM categories" in statement
            and "FOR UPDATE" in statement
        ):
            pids.append(conn.scalar(text("SELECT pg_backend_pid()")))
            ready.set()

    hook = (
        "after_cursor_execute"
        if order == "deactivate_first"
        else "before_cursor_execute"
    )
    event.listen(api_engine, hook, api_gate)
    with (
        setup.scenario.engine.connect() as holder,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        root = holder.begin()
        futures: list[Future[Any]] = []
        try:
            configure_owner(holder)
            if order == "deactivate_first":
                writer = pool.submit(setup.client.delete, url, headers=headers)
                futures.append(writer)
                ensure(ready.wait(3))
                selection_ready = Event()
                selection_pids: list[int] = []
                selection = pool.submit(
                    replacement_worker,
                    setup,
                    access,
                    desired(setup, "682.1723"),
                    selection_ready,
                    selection_pids,
                )
                futures.append(selection)
                ensure(
                    selection_ready.wait(3)
                    and blocked(setup, selection_pids[0], pids[0], selection)
                )
                release.set()
                ensure(
                    writer.result(timeout=12).status_code == 204
                    and selection.result(timeout=12) == "category"
                )
                ensure(aggregate(setup) == (Decimal("682.1723"), Decimal(0), 0))
            else:
                category_ready = Event()
                selection_pids = []

                def select_before_dml() -> None:
                    def gate(
                        conn: Connection,
                        cursor: Any,
                        statement: str,
                        parameters: Any,
                        context: Any,
                        many: bool,
                    ) -> None:
                        # Before child INSERT and its implicit FK KEY SHARE:
                        # that lock cannot mask missing selection SHARE.
                        if "FROM categories" in statement:
                            category_ready.set()
                            ensure(release.wait(3))

                    with setup.scenario.engine.begin() as connection:
                        configure_owner(connection)
                        selection_pids.append(
                            connection.scalar(text("SELECT pg_backend_pid()"))
                        )
                        event.listen(connection, "after_cursor_execute", gate)
                        try:
                            result = replace_allocations_in_transaction(
                                access=access,
                                connection=connection,
                                transaction_id=setup.parents["a"],
                                allocations=desired(setup, "682.1723"),
                            )
                        finally:
                            event.remove(connection, "after_cursor_execute", gate)
                    retain_after_commit(setup, result, set())

                staged_selection = pool.submit(select_before_dml)
                futures.append(staged_selection)
                ensure(category_ready.wait(3))
                before = snapshot_allocation_database(setup.scenario.engine).rows[-2]
                writer = pool.submit(setup.client.delete, url, headers=headers)
                futures.append(writer)
                ensure(
                    ready.wait(3) and blocked(setup, pids[0], selection_pids[0], writer)
                )
                release.set()
                staged_selection.result(timeout=12)
                ensure(writer.result(timeout=12).status_code == 204)
                ensure(
                    snapshot_allocation_database(setup.scenario.engine).rows[-2]
                    == before
                )
                ensure(
                    aggregate(setup) == (Decimal("682.1723"), Decimal("682.1723"), 1)
                )
        finally:
            release.set()
            if root.is_active:
                root.rollback()
            try:
                for future in futures:
                    future.result(timeout=12)
            finally:
                event.remove(api_engine, hook, api_gate)


@pytest.mark.parametrize("target", ["transaction", "category"])
@pytest.mark.parametrize("operation", ["delete", "rekey"])
@pytest.mark.parametrize("order", ["child_first", "parent_first"])
@private_transaction_failures
def test_allocation_parent_fk_races(
    allocation_setup: AllocationSetup, target: str, operation: str, order: str
) -> None:
    setup = allocation_setup
    model = Transaction if target == "transaction" else Category
    key = setup.parents["a"] if target == "transaction" else setup.categories["a"][0]
    replacement_key = uuid4()
    with setup.scenario.engine.connect() as observer:
        original = dict(
            observer.execute(select(model).where(model.id == key)).mappings().one()
        )
    values = row_values(setup)
    ready, pids = Event(), []

    def parent_change(connection: Connection) -> None:
        connection.execute(
            delete(model).where(model.id == key)
            if operation == "delete"
            else update(model).where(model.id == key).values(id=replacement_key)
        )

    def child_change(connection: Connection) -> None:
        raw_allocation(connection, values)

    def waiter() -> str:
        try:
            with setup.scenario.engine.begin() as connection:
                configure_owner(connection)
                pids.append(connection.scalar(text("SELECT pg_backend_pid()")))
                ready.set()
                (parent_change if order == "child_first" else child_change)(connection)
            return "unexpected_commit"
        except DBAPIError as error:
            ensure(
                getattr(error.orig, "sqlstate", None) == "23503"
                and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
                == "fk_transaction_allocations_ledger_" + target
            )
            return "fk"

    with (
        setup.scenario.engine.connect() as holder,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        root = holder.begin()
        future = None
        committed = False
        try:
            configure_owner(holder)
            pid = holder.scalar(text("SELECT pg_backend_pid()"))
            (child_change if order == "child_first" else parent_change)(holder)
            future = pool.submit(waiter)
            ensure(ready.wait(3) and blocked(setup, pids[0], pid, future))
            root.commit()
            committed = True
            if order == "child_first":
                setup.ownership.record_committed_creations(ids=(values["id"],))
            ensure(future.result(timeout=12) == "fk")
            with setup.scenario.engine.connect() as observer:
                parent = (
                    observer.execute(select(model).where(model.id == key))
                    .mappings()
                    .one_or_none()
                )
                children = list(
                    observer.execute(
                        select(TransactionAllocation).where(
                            TransactionAllocation.id == values["id"]
                        )
                    ).mappings()
                )
            ensure(
                (
                    parent is not None
                    and dict(parent) == original
                    and len(children) == 1
                    and dict(children[0])
                    == {
                        **values,
                        "created_at": children[0]["created_at"],
                        "updated_at": children[0]["updated_at"],
                    }
                )
                if order == "child_first"
                else (parent is None and not children)
            )
        finally:
            if root.is_active:
                root.rollback()
            try:
                if future is not None:
                    future.result(timeout=12)
            finally:
                if committed and order == "parent_first":
                    with setup.scenario.engine.begin() as connection:
                        if operation == "delete":
                            connection.execute(insert(model).values(**original))
                        else:
                            connection.execute(
                                update(model)
                                .where(model.id == replacement_key)
                                .values(**original)
                            )
