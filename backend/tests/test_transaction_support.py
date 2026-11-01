import importlib
import importlib.util
import traceback
from datetime import date
from decimal import Decimal

import pytest
import transaction_support as support
from allocation_support import snapshot_allocation_database
from sqlalchemy import event, select, update
from tenant_support import TenantScenario
from test_transaction_schema_postgres import SchemaSetup
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_api_support import snapshot_aggregate_database

from app.models import Transaction, TransactionDirection, TransactionKind, User

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@support.private_transaction_failures
def test_complete_snapshots_observe_mfa_policy_at_head(
    transaction_setup: SchemaSetup,
) -> None:
    engine = transaction_setup.scenario.engine
    user_id = transaction_setup.pair.a.user_id
    readers = (
        support.snapshot_database,
        snapshot_allocation_database,
        snapshot_aggregate_database,
    )
    before = [reader(engine) for reader in readers]
    with engine.begin() as connection:
        connection.execute(
            update(User)
            .where(User.id == user_id)
            .values(mfa_required=True, updated_at=User.updated_at)
        )
    after = [reader(engine) for reader in readers]
    for old, new in zip(before, after, strict=True):
        support.ensure(old != new)
        support.ensure(
            next(row for row in old.rows[0] if row.id == user_id).mfa_required is False
        )
        support.ensure(
            next(row for row in new.rows[0] if row.id == user_id).mfa_required is True
        )
        support.ensure(old.rows[1:] == new.rows[1:])


def test_private_failure_unwinds_work_frame() -> None:
    assert importlib.util.find_spec("transaction_support") is not None, (
        "Private transaction boundary must exist"
    )
    finished: list[bool] = []

    @support.private_transaction_failures
    def work() -> None:
        try:
            support.ensure(False)
        finally:
            finished.append(True)

    with pytest.raises(AssertionError) as caught:
        work()
    assert finished == [True]
    assert str(caught.value) == "Private transaction assertion failed"
    assert all(frame.name != "work" for frame in traceback.extract_tb(caught.tb))
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    "case", ["unexpected", "pytest_failure", "success", "cancellation"]
)
def test_boundary_preserves_failure_and_cancellation(case: str) -> None:
    assert importlib.util.find_spec("transaction_support") is not None

    @support.private_transaction_failures
    def work() -> None:
        if case == "unexpected":
            raise ValueError("Synthetic private diagnostic")
        if case == "pytest_failure":
            pytest.fail("Synthetic private diagnostic")
        if case == "cancellation":
            raise KeyboardInterrupt

    if case in {"unexpected", "pytest_failure"}:
        with pytest.raises(
            AssertionError, match="^Private transaction assertion failed$"
        ):
            work()
    elif case == "cancellation":
        with pytest.raises(KeyboardInterrupt):
            work()
    else:
        work()


@support.private_transaction_failures
def test_committed_transaction_ownership(transaction_setup: SchemaSetup) -> None:
    assert hasattr(support, "transactions"), "Transaction ownership must exist"
    setup = transaction_setup
    with support.transactions(setup.scenario) as first:
        a = first.commit_transaction(
            ledger_id=setup.pair.a.ledger_id,
            created_by_user_id=setup.pair.a.user_id,
            direction=TransactionDirection.OUTFLOW,
            transaction_kind=TransactionKind.PURCHASE,
            amount=Decimal("682.1723"),
            currency="USD",
            occurred_on=date(2026, 1, 2),
        )
        independent = TenantScenario(setup.scenario.engine)
        try:
            pair = independent.commit_pair()
            with support.transactions(independent) as second:
                b = second.commit_transaction(
                    ledger_id=pair.b.ledger_id,
                    created_by_user_id=pair.b.user_id,
                    direction=TransactionDirection.OUTFLOW,
                    transaction_kind=TransactionKind.PURCHASE,
                    amount=Decimal("0"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
                first.cleanup()
                with setup.scenario.engine.connect() as connection:
                    support.ensure(
                        connection.scalar(
                            select(Transaction.id).where(Transaction.id == a)
                        )
                        is None
                    )
                    support.ensure(
                        connection.scalar(
                            select(Transaction.id).where(Transaction.id == b)
                        )
                        == b
                    )
        finally:
            try:
                independent.cleanup()
            finally:
                independent._close()


@support.private_transaction_failures
def test_failed_commit_does_not_register_or_delete(
    transaction_setup: SchemaSetup,
) -> None:
    setup = transaction_setup
    engine = setup.scenario.engine
    before = support.snapshot_database(engine)

    def refuse_commit(connection: object) -> None:
        raise RuntimeError("Synthetic commit failure")

    with support.transactions(setup.scenario) as facts:
        event.listen(engine, "commit", refuse_commit)
        try:
            with pytest.raises(RuntimeError):
                facts.commit_transaction(
                    ledger_id=setup.pair.a.ledger_id,
                    created_by_user_id=setup.pair.a.user_id,
                    direction=TransactionDirection.OUTFLOW,
                    transaction_kind=TransactionKind.PURCHASE,
                    amount=Decimal("682.1723"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
        finally:
            event.remove(engine, "commit", refuse_commit)
        support.ensure(not facts._ids)
        support.ensure(support.snapshot_database(engine) == before)
        facts.cleanup()
        support.ensure(support.snapshot_database(engine) == before)


@support.private_transaction_failures
def test_base_cleanup_fails_closed_on_transaction_reference(
    transaction_setup: SchemaSetup,
) -> None:
    from sqlalchemy.exc import DBAPIError

    setup = transaction_setup
    with support.transactions(setup.scenario) as facts:
        facts.commit_transaction(
            ledger_id=setup.pair.a.ledger_id,
            created_by_user_id=setup.pair.a.user_id,
            direction=TransactionDirection.OUTFLOW,
            transaction_kind=TransactionKind.PURCHASE,
            amount=Decimal("0"),
            currency="USD",
            occurred_on=date(2026, 1, 2),
        )
        before = support.snapshot_database(setup.scenario.engine)
        with pytest.raises(DBAPIError):
            setup.scenario.cleanup()
        support.ensure(support.snapshot_database(setup.scenario.engine) == before)
