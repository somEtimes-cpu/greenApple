from dataclasses import replace
from decimal import Decimal
from importlib import import_module
from inspect import unwrap
from typing import Any
from uuid import uuid4

import pytest
from allocation_support import (
    AllocationOwnership,
    AllocationSetup,
    configure_owner,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from conftest import migration_config
from pydantic import ValidationError
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import DBAPIError
from tenant_support import TenantScenario
from test_allocation_service_postgres import desired
from test_payment_method_schema_postgres import owned_database
from transaction_support import Transactions, ensure, private_transaction_failures

from alembic import command
from app.models import Transaction
from app.transactions.allocations_contracts import (
    AllocationCategoryNotFound,
    AllocationInvariantError,
    AllocationTotalMismatch,
    AllocationTransactionNotFound,
    InvalidAllocationInput,
)

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


def aggregate(setup: AllocationSetup) -> Any:
    with setup.scenario.engine.connect() as observer:
        return observer.execute(
            text(
                "SELECT t.amount, coalesce(sum(a.amount),0), count(a.id) "
                "FROM transactions t LEFT JOIN transaction_allocations a "
                "ON a.transaction_id=t.id AND a.ledger_id=t.ledger_id "
                "WHERE t.id=:id GROUP BY t.id"
            ),
            {"id": setup.parents["a"]},
        ).one_or_none()


@private_transaction_failures
def test_parent_and_allocations_commit_once(allocation_setup: AllocationSetup) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    commits = [0]

    def count(connection: Any) -> None:
        commits[0] += 1

    old = aggregate(setup)
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        event.listen(connection, "commit", count)
        try:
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
                .values(amount=Decimal("782.1723"))
            )
            provisional = service.replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=setup.parents["a"],
                allocations=desired(setup, "282.1723", "500"),
            )
            ensure(
                aggregate(setup) == old and commits[0] == 0 and not setup.ownership._ids
            )
        except BaseException:
            event.remove(connection, "commit", count)
            raise
    event.remove(connection, "commit", count)
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in provisional.allocations)
    )
    ensure(
        commits[0] == 1
        and aggregate(setup) == (Decimal("782.1723"), Decimal("782.1723"), 2)
    )


@private_transaction_failures
def test_new_parent_and_set_have_one_publication_boundary(
    allocation_setup: AllocationSetup,
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    key = uuid4()
    pending = replace(setup, parents={"a": key})
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        connection.execute(
            text(
                "INSERT INTO transactions (id,ledger_id,created_by_user_id,direction,"
                "transaction_kind,amount,currency,occurred_on) "
                "SELECT :id,ledger_id,created_by_user_id,direction,transaction_kind,"
                "amount,currency,occurred_on FROM transactions "
                "WHERE id=:parent AND ledger_id=:ledger"
            ),
            {"id": key, "parent": setup.parents["a"], "ledger": access.ledger_id},
        )
        provisional = service.replace_allocations_in_transaction(
            access=access,
            connection=connection,
            transaction_id=key,
            allocations=desired(setup, "682.1723"),
        )
        ensure(
            aggregate(pending) is None
            and key not in setup.facts._ids
            and not setup.ownership._ids
        )
    setup.facts._ids.append(key)
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in provisional.allocations)
    )
    ensure(aggregate(pending) == (Decimal("682.1723"), Decimal("682.1723"), 1))


@pytest.mark.parametrize(
    "case",
    [
        "total",
        "input",
        "duplicate",
        "foreign_parent",
        "foreign_category",
        "after_return",
    ],
)
@pytest.mark.parametrize("parent", ["existing", "new"])
@private_transaction_failures
def test_allocation_failure_escapes_and_rolls_back_parent(
    allocation_setup: AllocationSetup, case: str, parent: str
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    before = snapshot_allocation_database(setup.scenario.engine)
    error: type[Exception] | None = None
    try:
        with setup.scenario.engine.begin() as connection:
            configure_owner(connection)
            target = setup.parents["a"]
            if parent == "new":
                target = uuid4()
                connection.execute(
                    text(
                        "INSERT INTO transactions (id,ledger_id,created_by_user_id,"
                        "direction,transaction_kind,amount,currency,occurred_on,notes) "
                        "SELECT :id,ledger_id,created_by_user_id,direction,"
                        "transaction_kind,amount,currency,occurred_on,notes "
                        "FROM transactions WHERE id=:parent AND ledger_id=:ledger"
                    ),
                    {
                        "id": target,
                        "parent": setup.parents["a"],
                        "ledger": access.ledger_id,
                    },
                )
            else:
                connection.execute(
                    select(Transaction.id)
                    .where(
                        Transaction.id == target,
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .with_for_update()
                )
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.id == target,
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .values(notes="Private changed parent notes")
                )
            supplied = desired(setup, "682.1723")
            if case == "total":
                supplied = desired(setup, "682.1722")
            elif case == "input":
                supplied = desired(setup, "0")
            elif case == "duplicate":
                supplied = desired(setup, "341.0861", "341.0862", indexes=(0, 0))
            elif case == "foreign_parent":
                target = setup.parents["b"]
            elif case == "foreign_category":
                supplied = desired(setup, "682.1723", actor="b")
            service.replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=target,
                allocations=supplied,
            )
            if case == "after_return":
                raise RuntimeError("Private outer materialization failure")
    except Exception as caught:
        error = type(caught)
    expected = {
        "total": AllocationTotalMismatch,
        "input": ValidationError,
        "duplicate": InvalidAllocationInput,
        "foreign_parent": AllocationTransactionNotFound,
        "foreign_category": AllocationCategoryNotFound,
        "after_return": RuntimeError,
    }[case]
    ensure(error is expected and not setup.ownership._ids)
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@private_transaction_failures
def test_failure_after_provisional_return_rolls_back(
    allocation_setup: AllocationSetup,
) -> None:
    unwrap(test_allocation_failure_escapes_and_rolls_back_parent)(
        allocation_setup, "after_return", "existing"
    )


@private_transaction_failures
def test_pure_failure_requires_outer_rollback(
    allocation_setup: AllocationSetup,
) -> None:
    # A domain error does not abort PostgreSQL. The outer context, not an implicit
    # SQL error, must undo earlier valid writes. Sensitivity mutates this owner.
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    before = snapshot_allocation_database(setup.scenario.engine)
    failed = False
    try:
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
                .values(notes="Private rollback sentinel")
            )
            service.replace_allocations_in_transaction(
                access=access,
                connection=connection,
                transaction_id=setup.parents["a"],
                allocations=desired(setup, "682.1722"),
            )
    except AllocationTotalMismatch:
        failed = True
    ensure(failed)
    ensure(snapshot_allocation_database(setup.scenario.engine) == before)


@pytest.mark.parametrize("fault", ["constraint", "invariant", "timeout"])
@pytest.mark.parametrize("parent", ["new", "existing"])
@private_transaction_failures
def test_postwrite_and_lock_failures_rollback_parent(
    allocation_setup: AllocationSetup, fault: str, parent: str
) -> None:
    setup = allocation_setup
    service = import_module("app.transactions.allocations")
    access = setup.access()
    before = snapshot_allocation_database(setup.scenario.engine)
    holder = setup.scenario.engine.connect()
    armed = False
    target = setup.parents["a"]

    def inject(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        nonlocal armed
        if armed or not statement.startswith("INSERT INTO transaction_allocations"):
            return
        armed = True
        if fault == "constraint":
            conn.execute(
                text(
                    "UPDATE transaction_allocations SET amount=0 "
                    "WHERE ledger_id=:ledger AND transaction_id=:id"
                ),
                {"ledger": access.ledger_id, "id": target},
            )
        else:
            conn.execute(
                text(
                    "UPDATE transaction_allocations SET user_confirmed=true "
                    "WHERE ledger_id=:ledger AND transaction_id=:id"
                ),
                {"ledger": access.ledger_id, "id": target},
            )

    if fault == "timeout":
        from app.models import Category

        holder.execute(
            select(Category.id)
            .where(Category.id == setup.categories["a"][0])
            .with_for_update()
        )
    else:
        event.listen(setup.scenario.engine, "after_cursor_execute", inject)
    classification: tuple[str, str | None] | None = None
    try:
        try:
            with setup.scenario.engine.begin() as connection:
                configure_owner(connection)
                if parent == "new":
                    target = uuid4()
                    connection.execute(
                        text(
                            "INSERT INTO transactions (id,ledger_id,created_by_user_id,"
                            "direction,transaction_kind,amount,currency,occurred_on) "
                            "SELECT :id,ledger_id,created_by_user_id,direction,"
                            "transaction_kind,amount,currency,occurred_on "
                            "FROM transactions WHERE id=:parent AND ledger_id=:ledger"
                        ),
                        {
                            "id": target,
                            "parent": setup.parents["a"],
                            "ledger": access.ledger_id,
                        },
                    )
                connection.execute(
                    select(Transaction.id)
                    .where(
                        Transaction.id == target,
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .with_for_update()
                )
                connection.execute(
                    update(Transaction)
                    .where(
                        Transaction.id == target,
                        Transaction.ledger_id == access.ledger_id,
                    )
                    .values(notes="Private pre-failure parent edit")
                )
                service.replace_allocations_in_transaction(
                    access=access,
                    connection=connection,
                    transaction_id=target,
                    allocations=desired(setup, "682.1723"),
                )
        except DBAPIError as caught:
            classification = ("database", getattr(caught.orig, "sqlstate", None))
        except AllocationInvariantError:
            classification = ("invariant", None)
    finally:
        if fault != "timeout":
            event.remove(setup.scenario.engine, "after_cursor_execute", inject)
        holder.rollback()
        holder.close()
    ensure(
        classification
        == {
            "constraint": ("database", "23514"),
            "invariant": ("invariant", None),
            "timeout": ("database", "55P03"),
        }[fault]
    )
    ensure(
        snapshot_allocation_database(setup.scenario.engine) == before
        and not setup.ownership._ids
    )


@pytest.mark.parametrize("phase", ["before_commit", "lost_ack"])
@private_transaction_failures
def test_commit_failure_never_publishes_or_claims_ids(
    allocation_setup: AllocationSetup, phase: str
) -> None:
    template = allocation_setup
    with owned_database(template.scenario.engine) as engine:
        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        patch = pytest.MonkeyPatch()
        try:
            pair = scenario.commit_pair()
            facts = Transactions(scenario)
            with template.scenario.engine.connect() as observer:
                parent = dict(
                    observer.execute(
                        select(Transaction).where(
                            Transaction.id == template.parents["a"]
                        )
                    )
                    .mappings()
                    .one()
                )
            parent.pop("id")
            parent.pop("created_from_proposal_id")
            parent.pop("merchant_id")
            parent["ledger_id"] = pair.a.ledger_id
            parent["created_by_user_id"] = pair.a.user_id
            parent.pop("created_at")
            parent.pop("updated_at")
            key = facts.commit_transaction(**parent)
            with engine.begin() as connection:
                category = scenario.insert_category(
                    connection,
                    ledger_id=pair.a.ledger_id,
                    name="Private uncertain category",
                    direction_scope="both",
                )
            setup = replace(
                template,
                scenario=scenario,
                pair=pair,
                facts=facts,
                ownership=AllocationOwnership(engine),
                parents={"a": key},
                categories={"a": (category,)},
            )
            before = snapshot_allocation_database(engine)
            access = setup.access()
            service = import_module("app.transactions.allocations")
            original = engine.dialect.do_commit

            def fail_commit(dbapi: Any) -> None:
                if phase == "lost_ack":
                    original(dbapi)
                raise RuntimeError("Synthetic commit acknowledgement failure")

            patch.setattr(engine.dialect, "do_commit", fail_commit)
            failed = False
            try:
                with engine.begin() as connection:
                    configure_owner(connection)
                    provisional = service.replace_allocations_in_transaction(
                        access=access,
                        connection=connection,
                        transaction_id=key,
                        allocations=desired(setup, "682.1723"),
                    )
                setup.ownership.record_committed_creations(
                    ids=tuple(row.id for row in provisional.allocations)
                )
            except RuntimeError:
                failed = True
            finally:
                patch.undo()
            ensure(failed and not setup.ownership._ids)
            after = snapshot_allocation_database(engine)
            if phase == "before_commit":
                ensure(after == before)
            else:
                ensure(after.rows[:-1] == before.rows[:-1] and len(after.rows[-1]) == 1)
                setup.ownership.cleanup()
                ensure(snapshot_allocation_database(engine) == after)
                with pytest.raises(DBAPIError):
                    facts.cleanup()
        finally:
            patch.undo()
            scenario._close()
        # Exclusively owned database teardown, not adopted row ownership, owns
        # the deliberately uncertain committed aggregate remaining in this test.
