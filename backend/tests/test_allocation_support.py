from datetime import date
from decimal import Decimal
from importlib import import_module
from uuid import uuid4

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import DBAPIError
from tenant_support import TenantScenario
from test_transaction_schema_postgres import SchemaSetup
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import ensure, private_transaction_failures, transactions

from app.models import TransactionAllocation, TransactionDirection, TransactionKind

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_allocation_snapshot_representation_preserves_equality() -> None:
    support = import_module("allocation_support")
    before = support.AllocationSnapshot((("Private financial sentinel",),))
    ensure(before == support.AllocationSnapshot((("Private financial sentinel",),)))
    ensure(before != support.AllocationSnapshot((("Different private state",),)))
    ensure("Private financial sentinel" not in repr(before))


@private_transaction_failures
def test_allocation_ownership_after_commit_only(transaction_setup: SchemaSetup) -> None:
    support = import_module("allocation_support")
    setup = transaction_setup
    with (
        transactions(setup.scenario) as facts,
        support.allocations_owned(setup.scenario) as owner,
    ):
        parent = facts.commit_transaction(
            ledger_id=setup.pair.a.ledger_id,
            created_by_user_id=setup.pair.a.user_id,
            direction=TransactionDirection.OUTFLOW,
            transaction_kind=TransactionKind.PURCHASE,
            amount=Decimal("682.1723"),
            currency="USD",
            occurred_on=date(2026, 1, 2),
        )
        with setup.scenario.engine.begin() as connection:
            category = setup.scenario.insert_category(
                connection,
                ledger_id=setup.pair.a.ledger_id,
                name="Private ownership category",
                direction_scope="both",
            )
        key = uuid4()
        values = dict(
            id=key,
            ledger_id=setup.pair.a.ledger_id,
            transaction_id=parent,
            category_id=category,
            amount=Decimal("682.1723"),
            source="user",
        )
        with setup.scenario.engine.connect() as connection, connection.begin():
            connection.execute(insert(TransactionAllocation).values(**values))
            ensure(not owner._ids)
            connection.rollback()
        ensure(not owner._ids)
        # The rolled-back key can be committed by another operation without the
        # first owner acquiring it. Only the acknowledged creation is registered.
        other = support.AllocationOwnership(setup.scenario.engine)
        try:
            with setup.scenario.engine.begin() as connection:
                connection.execute(insert(TransactionAllocation).values(**values))
            other.record_committed_creations(ids=(key,))
            owner.cleanup()
            with setup.scenario.engine.connect() as connection:
                ensure(
                    connection.scalar(
                        select(TransactionAllocation.id).where(
                            TransactionAllocation.id == key
                        )
                    )
                    == key
                )
            with pytest.raises(DBAPIError):
                facts.cleanup()
            with pytest.raises(DBAPIError):
                setup.scenario.cleanup()
            ensure(not owner._ids)
        finally:
            other.cleanup()


@private_transaction_failures
def test_allocation_cleanup_is_exact(transaction_setup: SchemaSetup) -> None:
    support = import_module("allocation_support")
    engine = transaction_setup.scenario.engine
    independent = TenantScenario(engine)
    try:
        pair = independent.commit_pair()
        with (
            transactions(transaction_setup.scenario) as first,
            transactions(independent) as second,
            support.allocations_owned(transaction_setup.scenario) as first_owner,
            support.allocations_owned(independent) as second_owner,
        ):
            keys = []
            for scenario, tenant, facts, owner in (
                (
                    transaction_setup.scenario,
                    transaction_setup.pair.a,
                    first,
                    first_owner,
                ),
                (independent, pair.b, second, second_owner),
            ):
                parent = facts.commit_transaction(
                    ledger_id=tenant.ledger_id,
                    created_by_user_id=tenant.user_id,
                    direction=TransactionDirection.OUTFLOW,
                    transaction_kind=TransactionKind.PURCHASE,
                    amount=Decimal("682.1723"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
                with engine.begin() as connection:
                    category = scenario.insert_category(
                        connection,
                        ledger_id=tenant.ledger_id,
                        name="Private ownership category",
                        direction_scope="both",
                    )
                    key = uuid4()
                    connection.execute(
                        insert(TransactionAllocation).values(
                            id=key,
                            ledger_id=tenant.ledger_id,
                            transaction_id=parent,
                            category_id=category,
                            amount=Decimal("682.1723"),
                            source="user",
                        )
                    )
                owner.record_committed_creations(ids=(key,))
                keys.append(key)
            first_owner.cleanup()
            with engine.connect() as connection:
                ensure(
                    connection.scalar(
                        select(TransactionAllocation.id).where(
                            TransactionAllocation.id == keys[0]
                        )
                    )
                    is None
                )
                ensure(
                    connection.scalar(
                        select(TransactionAllocation.id).where(
                            TransactionAllocation.id == keys[1]
                        )
                    )
                    == keys[1]
                )
    finally:
        try:
            independent.cleanup()
        finally:
            independent._close()
