from datetime import date
from decimal import Decimal

from allocation_support import (
    AllocationOwnership,
    AllocationSetup,
    snapshot_allocation_database,
)
from allocation_support import allocation_setup as _allocation_setup
from conftest import migration_config
from payment_method_support import methods
from sqlalchemy import insert
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import inventory, owned_database
from transaction_support import (
    ensure,
    private_transaction_failures,
    snapshot_database,
    transactions,
)

from alembic import command
from app.models import (
    AllocationSource,
    TransactionAllocation,
    TransactionDirection,
    TransactionKind,
    TransactionStatus,
)

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


@private_transaction_failures
def test_allocation_upgrade_and_exact_downgrade(
    allocation_setup: AllocationSetup,
) -> None:
    with owned_database(allocation_setup.scenario.engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261006_0004")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            with engine.begin() as connection:
                categories = [
                    scenario.insert_category(
                        connection,
                        ledger_id=tenant.ledger_id,
                        name=name,
                        direction_scope="both",
                        is_system=system,
                        is_active=active,
                    )
                    for tenant in (pair.a, pair.b)
                    for name, system, active in (
                        ("Private migration category", False, True),
                        ("Private inactive category", False, False),
                        ("Unclassified", True, True),
                    )
                ]
            with methods(scenario) as payments, transactions(scenario) as facts:
                cash = payments.commit_method(
                    ledger_id=pair.a.ledger_id, type="cash", active=False
                )
                card = payments.commit_method(
                    ledger_id=pair.b.ledger_id,
                    type="card",
                    last_four="7391",
                    nickname="Private migration payment",
                )
                parents = [
                    facts.commit_transaction(
                        ledger_id=tenant.ledger_id,
                        created_by_user_id=tenant.user_id,
                        direction=TransactionDirection.OUTFLOW,
                        transaction_kind=TransactionKind.PURCHASE,
                        amount=amount,
                        currency="USD",
                        occurred_on=date(2026, 1, 2),
                        payment_method_id=method,
                        notes="Private predecessor fact",
                        status=status,
                    )
                    for tenant, method in ((pair.a, cash), (pair.b, card))
                    for amount, status in (
                        (Decimal("682.1723"), TransactionStatus.CONFIRMED),
                        (Decimal("0"), TransactionStatus.VOIDED),
                    )
                ]
                before = snapshot_database(engine)
                original_inventory = inventory(engine)
                command.upgrade(config, "20261006_0005")
                new = snapshot_allocation_database(engine)
                ensure(
                    new.rows[:-1] == tuple(tuple(table) for table in before.rows)
                    and not new.rows[-1]
                )
                head_inventory = inventory(engine)
                ensure(all(item in head_inventory for item in original_inventory))
                additions = [
                    item for item in head_inventory if item not in original_inventory
                ]
                ensure(
                    {item[1] for item in additions}
                    == {
                        "transaction_allocations",
                        "transaction_allocations_pkey",
                        "fk_transaction_allocations_ledger",
                        "fk_transaction_allocations_ledger_transaction",
                        "fk_transaction_allocations_ledger_category",
                        "ck_transaction_allocations_amount_bounds",
                        "ck_transaction_allocations_confidence_bounds",
                        "ck_transaction_allocations_source",
                        "ux_transaction_allocations_ledger_transaction_category",
                        "ix_transaction_allocations_ledger_category",
                        "ux_transactions_ledger_id_id",
                        "ux_categories_ledger_id_id",
                    }
                )
                owner = AllocationOwnership(engine)
                with engine.begin() as connection:
                    key = connection.scalar(
                        insert(TransactionAllocation)
                        .values(
                            ledger_id=pair.a.ledger_id,
                            transaction_id=parents[0],
                            category_id=categories[0],
                            amount=Decimal("682.1723"),
                            source=AllocationSource.USER,
                        )
                        .returning(TransactionAllocation.id)
                    )
                ensure(key is not None)
                assert key is not None
                owner.record_committed_creations(ids=(key,))
                command.downgrade(config, "20261006_0004")
                ensure(
                    inventory(engine) == original_inventory
                    and snapshot_database(engine) == before
                )
                command.upgrade(config, "20261006_0005")
                ensure(inventory(engine) == head_inventory)
                restored = snapshot_allocation_database(engine)
                ensure(
                    restored.rows[:-1] == tuple(tuple(table) for table in before.rows)
                    and not restored.rows[-1]
                )
                owner.cleanup()
        finally:
            try:
                scenario.cleanup()
            finally:
                scenario._close()
