from datetime import date
from decimal import Decimal

from conftest import migration_config
from payment_method_support import methods
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import inventory, owned_database
from test_transaction_schema_postgres import SchemaSetup
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import (
    ensure,
    private_transaction_failures,
    snapshot_database,
    snapshot_transactions,
    transactions,
)

from alembic import command
from app.models import TransactionDirection, TransactionKind

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_populated_predecessor_upgrade_exact_downgrade(
    transaction_setup: SchemaSetup,
) -> None:
    with owned_database(transaction_setup.scenario.engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261005_0003")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            with engine.begin() as connection:
                for tenant in (pair.a, pair.b):
                    scenario.insert_category(
                        connection,
                        ledger_id=tenant.ledger_id,
                        name="Private category",
                        direction_scope="both",
                    )
            with methods(scenario) as owned:
                owned.commit_method(
                    ledger_id=pair.a.ledger_id, type="cash", active=False
                )
                cards = [
                    owned.commit_method(
                        ledger_id=tenant.ledger_id,
                        type="card",
                        last_four="7391",
                        nickname="Private identical payment",
                    )
                    for tenant in (pair.a, pair.a, pair.b)
                ]
                before = snapshot_database(engine, include_transactions=False)
                before_schema = inventory(engine)
                command.upgrade(config, "20261006_0004")
                ensure(snapshot_database(engine, include_transactions=False) == before)
                ensure(not snapshot_transactions(engine).rows)
                after_schema = inventory(engine)
                ensure(all(item in after_schema for item in before_schema))
                additions = [item for item in after_schema if item not in before_schema]
                ensure(
                    {item[1] for item in additions}
                    == {
                        "transactions",
                        "transactions_pkey",
                        "transactions_ledger_id_fkey",
                        "transactions_created_by_user_id_fkey",
                        "fk_transactions_ledger_payment_method",
                        "ux_payment_methods_ledger_id_id",
                        "ix_transactions_ledger_occurred_on_id",
                        "ix_transactions_ledger_payment_method",
                        "ck_transactions_direction",
                        "ck_transactions_kind",
                        "ck_transactions_status",
                        "ck_transactions_direction_kind",
                        "ck_transactions_amount_bounds",
                        "ck_transactions_currency_shape",
                        "ck_transactions_merchant_display_name_nonblank_length",
                        "ck_transactions_source_name_nonblank_length",
                        "ck_transactions_notes_nonblank",
                    }
                )
                with transactions(scenario) as facts:
                    facts.commit_transaction(
                        ledger_id=pair.a.ledger_id,
                        created_by_user_id=pair.a.user_id,
                        direction=TransactionDirection.OUTFLOW,
                        transaction_kind=TransactionKind.PURCHASE,
                        amount=Decimal("682.1723"),
                        currency="USD",
                        occurred_on=date(2026, 1, 2),
                        payment_method_id=cards[0],
                        notes="Private migration history",
                    )
                    ensure(bool(snapshot_transactions(engine).rows))
                    command.downgrade(config, "20261005_0003")
                    ensure(inventory(engine) == before_schema)
                    ensure(
                        snapshot_database(engine, include_transactions=False) == before
                    )
                    command.upgrade(config, "20261006_0004")
                    ensure(inventory(engine) == after_schema)
                    ensure(
                        snapshot_database(engine, include_transactions=False) == before
                    )
                    ensure(not snapshot_transactions(engine).rows)
        finally:
            try:
                scenario.cleanup()
            finally:
                scenario._close()
