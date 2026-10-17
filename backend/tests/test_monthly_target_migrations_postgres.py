"""Only the new reference table changes across an owned migration cycle."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

from conftest import migration_config
from sqlalchemy import Engine, insert, inspect, text
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database
from transaction_api_support import snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from alembic import command
from app.models import (
    AuditEvent,
    Category,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)

pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_target_migration_preserves_eight_tables(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261007_0006")
        with Session(engine) as session, session.begin():
            user_id, ledger_id = owner(session)
            category_id, payment_id, transaction_id = uuid4(), uuid4(), uuid4()
            session.execute(
                insert(Category).values(
                    id=category_id,
                    ledger_id=ledger_id,
                    name="Fictional migration category",
                    direction_scope="both",
                )
            )
            session.execute(
                insert(PaymentMethod).values(
                    id=payment_id,
                    ledger_id=ledger_id,
                    type="cash",
                )
            )
            session.execute(
                insert(Transaction).values(
                    id=transaction_id,
                    ledger_id=ledger_id,
                    created_by_user_id=user_id,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("12.3400"),
                    currency="USD",
                    occurred_on=date(2026, 9, 3),
                    payment_method_id=payment_id,
                    notes="Fictional preserved fact",
                )
            )
            session.execute(
                insert(TransactionAllocation).values(
                    ledger_id=ledger_id,
                    transaction_id=transaction_id,
                    category_id=category_id,
                    amount=Decimal("12.3400"),
                    source="user",
                )
            )
            session.execute(
                insert(AuditEvent).values(
                    ledger_id=ledger_id,
                    user_id=user_id,
                    event_type="transaction.created",
                    resource_type="transaction",
                    resource_id=transaction_id,
                    request_id="fictional-predecessor",
                    metadata_json=None,
                )
            )
        predecessor = snapshot_aggregate_database(engine)
        ensure(len(predecessor.rows) == 8 and all(predecessor.rows))
        predecessor_schema = inventory(engine)
        ensure(
            set(inspect(engine).get_table_names())
            == {
                "alembic_version",
                "users",
                "ledgers",
                "ledger_memberships",
                "categories",
                "payment_methods",
                "transactions",
                "transaction_allocations",
                "audit_events",
            }
        )

        command.upgrade(config, "20261016_0007")
        ensure(snapshot_aggregate_database(engine) == predecessor)
        head_schema = inventory(engine)
        ensure(all(item in head_schema for item in predecessor_schema))
        ensure(
            set(inspect(engine).get_table_names())
            == {
                "alembic_version",
                "users",
                "ledgers",
                "ledger_memberships",
                "categories",
                "payment_methods",
                "transactions",
                "transaction_allocations",
                "audit_events",
                "monthly_targets",
            }
        )
        with engine.begin() as connection:
            ensure(connection.scalar(text("SELECT count(*) FROM monthly_targets")) == 0)
            target_id, audit_id = uuid4(), uuid4()
            connection.execute(
                text(
                    "INSERT INTO monthly_targets "
                    "(id,ledger_id,month,currency,target_amount,notes) "
                    "VALUES (:id,:ledger,:month,'USD',0,NULL)"
                ),
                {"id": target_id, "ledger": ledger_id, "month": date(2026, 9, 1)},
            )
            connection.execute(
                insert(AuditEvent).values(
                    id=audit_id,
                    ledger_id=ledger_id,
                    user_id=user_id,
                    event_type="monthly_target.created",
                    resource_type="monthly_target",
                    resource_id=target_id,
                    request_id="fictional-target-migration",
                    metadata_json=None,
                )
            )
        # The later owned audit belongs to the new snapshot, not the old one.
        with_target_audit = snapshot_aggregate_database(engine)
        ensure(with_target_audit.rows[:7] == predecessor.rows[:7])
        ensure(len(with_target_audit.rows[7]) == len(predecessor.rows[7]) + 1)

        command.downgrade(config, "20261007_0006")
        ensure(inventory(engine) == predecessor_schema)
        ensure(snapshot_aggregate_database(engine) == with_target_audit)
        with engine.connect() as connection:
            ensure(
                connection.scalar(
                    text("SELECT count(*) FROM audit_events WHERE id=:id"),
                    {"id": audit_id},
                )
                == 1
            )

        command.upgrade(config, "20261016_0007")
        ensure(inventory(engine) == head_schema)
        ensure(snapshot_aggregate_database(engine) == with_target_audit)
        with engine.connect() as connection:
            ensure(connection.scalar(text("SELECT count(*) FROM monthly_targets")) == 0)
            ensure(
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == "20261016_0007"
            )
