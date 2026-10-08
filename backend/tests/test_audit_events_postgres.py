from datetime import date
from decimal import Decimal
from importlib import import_module
from uuid import uuid4

import pytest
from allocation_support import snapshot_allocation_database
from conftest import migration_config
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import inventory, owned_database
from transaction_support import ensure, private_transaction_failures, transactions

from alembic import command
from app.db.base import Base
from app.models import TransactionDirection, TransactionKind

pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_audit_schema_postgres(request: pytest.FixtureRequest) -> None:
    postgres_engine: Engine = request.getfixturevalue("postgres_engine")
    ensure("audit_events" in inspect(postgres_engine).get_table_names())
    audit = import_module("app.models").AuditEvent
    with postgres_engine.connect() as connection, connection.begin():
        key = connection.scalar(
            insert(audit)
            .values(event_type="future.producer", metadata_json=None)
            .returning(audit.id)
        )
        row = connection.execute(select(audit).where(audit.id == key)).one()
        ensure(row.created_at.utcoffset() is not None)
        ensure(
            connection.scalar(
                text("SELECT metadata_json IS NULL FROM audit_events WHERE id=:key"),
                {"key": key},
            )
            is True
        )
        for _ in range(2):
            connection.execute(
                insert(audit).values(
                    event_type="transaction.created", request_id="same-correlation"
                )
            )
        ensure(
            connection.scalar(
                text(
                    "SELECT count(*) FROM audit_events "
                    "WHERE request_id='same-correlation'"
                )
            )
            == 2
        )
        for values, state in (
            ({"event_type": None}, "23502"),
            ({"event_type": "x", "ledger_id": uuid4()}, "23503"),
            ({"event_type": "x", "user_id": uuid4()}, "23503"),
            ({"event_type": "x", "id": "not-a-uuid"}, "22P02"),
        ):
            observed = None
            try:
                with connection.begin_nested():
                    connection.execute(insert(audit).values(**values))
            except DBAPIError as error:
                observed = getattr(error.orig, "sqlstate", None)
            ensure(observed == state)
        columns = {
            c["name"]: str(c["type"])
            for c in inspect(connection).get_columns("audit_events")
        }
        ensure(
            columns["metadata_json"] == "JSONB" and columns["created_at"] == "TIMESTAMP"
        )
        connection.rollback()


@private_transaction_failures
def test_audit_upgrade_preserves_seven_table_predecessor_and_exact_downgrade(
    request: pytest.FixtureRequest,
) -> None:
    postgres_engine: Engine = request.getfixturevalue("postgres_engine")
    ensure("audit_events" in Base.metadata.tables)
    audit = import_module("app.models").AuditEvent
    from transaction_api_support import snapshot_aggregate_database

    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261006_0005")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            with engine.begin() as connection:
                category = scenario.insert_category(
                    connection,
                    ledger_id=pair.a.ledger_id,
                    name="Private migration category",
                    direction_scope="both",
                )
            with transactions(scenario) as facts:
                parent = facts.commit_transaction(
                    ledger_id=pair.a.ledger_id,
                    created_by_user_id=pair.a.user_id,
                    direction=TransactionDirection.OUTFLOW,
                    transaction_kind=TransactionKind.PURCHASE,
                    amount=Decimal("12.0000"),
                    currency="USD",
                    occurred_on=date(2026, 1, 2),
                )
                # Deliberately use the accepted seven-table observer at revision 0005.
                from app.models import AllocationSource, TransactionAllocation

                with engine.begin() as connection:
                    allocation = connection.scalar(
                        insert(TransactionAllocation)
                        .values(
                            ledger_id=pair.a.ledger_id,
                            transaction_id=parent,
                            category_id=category,
                            amount=Decimal("12.0000"),
                            source=AllocationSource.USER,
                        )
                        .returning(TransactionAllocation.id)
                    )
                before = snapshot_allocation_database(engine)
                before_schema = inventory(engine)
                command.upgrade(config, "20261007_0006")
                after = snapshot_aggregate_database(engine)
                ensure(after.rows[:-1] == before.rows and not after.rows[-1])
                head_schema = inventory(engine)
                ensure(all(item in head_schema for item in before_schema))
                ensure(
                    {item[1] for item in head_schema if item not in before_schema}
                    == {
                        "audit_events",
                        "audit_events_pkey",
                        "fk_audit_events_ledger",
                        "fk_audit_events_user",
                        "ix_audit_events_ledger_id",
                        "ix_audit_events_user_id",
                    }
                )
                with engine.begin() as connection:
                    connection.execute(
                        insert(audit).values(
                            ledger_id=pair.a.ledger_id,
                            user_id=pair.a.user_id,
                            event_type="transaction.created",
                            resource_type="transaction",
                            resource_id=parent,
                            metadata_json=None,
                        )
                    )
                ensure(bool(snapshot_aggregate_database(engine).rows[-1]))
                command.downgrade(config, "20261006_0005")
                ensure(
                    inventory(engine) == before_schema
                    and snapshot_allocation_database(engine) == before
                )
                command.upgrade(config, "20261007_0006")
                restored = snapshot_aggregate_database(engine)
                ensure(
                    inventory(engine) == head_schema
                    and restored.rows[:-1] == before.rows
                    and not restored.rows[-1]
                )
                with engine.begin() as connection:
                    from sqlalchemy import delete

                    connection.execute(
                        delete(TransactionAllocation).where(
                            TransactionAllocation.id == allocation
                        )
                    )
        finally:
            try:
                scenario.cleanup()
            finally:
                scenario._close()
