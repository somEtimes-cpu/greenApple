from datetime import date
from decimal import Decimal
from importlib import import_module, util
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, insert, select
from tenant_support import TenantScenario
from transaction_support import ensure, private_transaction_failures

from app.models import AuditEvent, Category, Transaction

pytest_plugins = ["transaction_support", "transaction_api_support"]


@private_transaction_failures
def test_aggregate_support_is_available() -> None:
    ensure(util.find_spec("transaction_api_support") is not None)


@private_transaction_failures
def test_operation_correlated_commit_witness_is_available() -> None:
    ensure(hasattr(import_module("transaction_api_support"), "observe_mutation"))


@private_transaction_failures
def test_aggregate_snapshot_retains_all_values_and_redacts(
    request: pytest.FixtureRequest,
) -> None:
    postgres_engine = request.getfixturevalue("postgres_engine")
    support = import_module("transaction_api_support")
    before = support.snapshot_aggregate_database(postgres_engine)
    ensure(len(before.rows) == 8)
    key = uuid4()
    try:
        with postgres_engine.begin() as connection:
            connection.execute(
                insert(AuditEvent).values(
                    id=key,
                    event_type="private.snapshot",
                    metadata_json={"private": "private-audit-metadata-sentinel"},
                )
            )
        after = support.snapshot_aggregate_database(postgres_engine)
        ensure(before != after and before.rows[:-1] == after.rows[:-1])
        ensure(
            str(key) not in repr(after)
            and key.hex not in str(after)
            and "private-audit-metadata-sentinel" not in repr(after)
        )
        ensure(
            after.rows[-1][-1].metadata_json
            == {"private": "private-audit-metadata-sentinel"}
        )
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(delete(AuditEvent).where(AuditEvent.id == key))
    ensure(support.snapshot_aggregate_database(postgres_engine) == before)


@private_transaction_failures
def test_aggregate_cleanup_uses_only_committed_keys(transaction_api_setup: Any) -> None:
    setup = transaction_api_setup
    owned = setup.ownership
    key = setup.commit_parent("a")
    other = uuid4()
    try:
        with setup.engine.begin() as connection:
            connection.execute(
                insert(AuditEvent).values(id=other, event_type="unrelated.producer")
            )
        owned.cleanup()
        with setup.engine.connect() as connection:
            ensure(
                connection.scalar(select(Transaction.id).where(Transaction.id == key))
                is None
            )
            ensure(
                connection.scalar(select(AuditEvent.id).where(AuditEvent.id == other))
                == other
            )
    finally:
        with setup.engine.begin() as connection:
            connection.execute(delete(AuditEvent).where(AuditEvent.id == other))


@private_transaction_failures
def test_aggregate_cleanup_refuses_unowned_audit_reference(
    transaction_api_setup: Any,
) -> None:
    setup = transaction_api_setup
    key = setup.commit_parent("a")
    unknown = uuid4()
    try:
        with setup.engine.begin() as connection:
            connection.execute(
                insert(AuditEvent).values(
                    id=unknown,
                    event_type="unowned.reference",
                    resource_type="transaction",
                    resource_id=key,
                )
            )
        rejected = False
        try:
            setup.ownership.cleanup()
        except ValueError:
            rejected = True
        ensure(rejected)
        with setup.engine.connect() as connection:
            ensure(
                connection.scalar(select(Transaction.id).where(Transaction.id == key))
                == key
            )
            ensure(
                connection.scalar(select(AuditEvent.id).where(AuditEvent.id == unknown))
                == unknown
            )
    finally:
        with setup.engine.begin() as connection:
            connection.execute(delete(AuditEvent).where(AuditEvent.id == unknown))


@private_transaction_failures
def test_failed_direct_creation_grants_no_ownership(transaction_api_setup: Any) -> None:
    setup = transaction_api_setup
    before = import_module("transaction_api_support").snapshot_aggregate_database(
        setup.engine
    )
    with pytest.raises(Exception):
        setup.commit_parent("a", currency="invalid")
    ensure(not setup.ownership.parents)
    ensure(
        import_module("transaction_api_support").snapshot_aggregate_database(
            setup.engine
        )
        == before
    )
    ensure(setup.categories["a"] != setup.categories["b"])
    with setup.engine.connect() as connection:
        ensure(
            bool(
                connection.scalar(
                    select(Category.id).where(Category.id == setup.categories["b"][0])
                )
            )
        )


@private_transaction_failures
def test_rollback_owner_cannot_delete_other_scenario_reused_parent_key(
    transaction_api_setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    support = import_module("transaction_api_support")
    setup = transaction_api_setup
    key = uuid4()
    monkeypatch.setattr(support, "uuid4", lambda: key)

    def reject_insert(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if context.isinsert and context.compiled.statement.table.name == "transactions":
            raise RuntimeError("Synthetic post-INSERT rollback")

    event.listen(setup.engine, "after_cursor_execute", reject_insert)
    try:
        with pytest.raises(RuntimeError):
            setup.commit_parent("a")
    finally:
        event.remove(setup.engine, "after_cursor_execute", reject_insert)
    ensure(not setup.ownership.parents)
    other = TenantScenario(setup.engine)
    owner = support.AggregateOwnership(other)
    try:
        pair = other.commit_pair()
        with setup.engine.begin() as connection:
            connection.execute(
                insert(Transaction).values(
                    id=key,
                    ledger_id=pair.b.ledger_id,
                    created_by_user_id=pair.b.user_id,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("12"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
            )
        owner.parents.add(key)
        setup.ownership.cleanup()
        with setup.engine.connect() as connection:
            ensure(
                connection.scalar(select(Transaction.id).where(Transaction.id == key))
                == key
            )
    finally:
        try:
            owner.cleanup()
        finally:
            try:
                other.cleanup()
            finally:
                other._close()


@private_transaction_failures
def test_cleanup_preflights_unowned_financial_graph_before_any_delete(
    transaction_api_setup: Any,
) -> None:
    setup = transaction_api_setup
    setup.commit_parent("a")
    unknown = uuid4()
    try:
        with setup.engine.begin() as connection:
            connection.execute(
                insert(Transaction).values(
                    id=unknown,
                    ledger_id=setup.pair.a.ledger_id,
                    created_by_user_id=setup.pair.a.user_id,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("12"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
            )
        support = import_module("transaction_api_support")
        before = support.snapshot_aggregate_database(setup.engine)
        rejected = False
        try:
            setup.ownership.cleanup()
        except ValueError:
            rejected = True
        ensure(rejected)
        ensure(support.snapshot_aggregate_database(setup.engine) == before)
    finally:
        with setup.engine.begin() as connection:
            connection.execute(delete(Transaction).where(Transaction.id == unknown))
