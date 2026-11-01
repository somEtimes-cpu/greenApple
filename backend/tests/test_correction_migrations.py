"""Populated additive migration and rollback on PostgreSQL and SQLite."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import (
    Engine,
    MetaData,
    Table,
    create_engine,
    insert,
    inspect,
    null,
    select,
    text,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import CorrectionEvent, Transaction


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261022_0016")
    old_transaction = Table("transactions", MetaData(), autoload_with=engine)
    for column in ("id", "ledger_id", "created_by_user_id"):
        old_transaction.c[column].type = Transaction.__table__.c[column].type
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        session.execute(
            insert(old_transaction).values(
                id=uuid4(),
                ledger_id=ledger,
                created_by_user_id=actor,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("0"),
                currency="USD",
                occurred_on=date(2026, 10, 31),
                notes="Synthetic preserved transaction",
            )
        )
    prior = MetaData()
    prior.reflect(engine)
    prior.remove(prior.tables["alembic_version"])
    with engine.connect() as connection:
        before = {
            table.name: connection.execute(select(table)).all()
            for table in prior.sorted_tables
        }
    schema = inventory(engine) if engine.dialect.name == "postgresql" else None
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    table = Table("correction_events", MetaData(), autoload_with=engine)
    assert all(
        not table.c[name].nullable
        for name in ("ledger_id", "corrected_value", "created_at")
    )
    assert table.c.user_id.nullable  # Deleted account attribution (ADR-0030).
    assert any(
        index["column_names"] == ["ledger_id", "entity_type", "entity_id"]
        for index in inspect(engine).get_indexes(table.name)
    )
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        else:
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
            assert str(table.c.corrected_value.type) == "JSONB"
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            user_id=actor,
            entity_type="transaction",
            entity_id=uuid4(),
            field_name="notes",
            previous_value=None,
            corrected_value=None,
            context_json=None,
        )
        for invalid in (
            {"ledger_id": uuid4()},
            {"user_id": uuid4()},
            {"ledger_id": None},
            {"entity_type": "proposal"},
            {"corrected_value": null()},
        ):
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(insert(CorrectionEvent).values(values | invalid))
        connection.execute(insert(CorrectionEvent).values(values))
        row = connection.execute(select(CorrectionEvent)).mappings().one()
        assert row["previous_value"] is None and row["corrected_value"] is None
        assert row["context_json"] is None and row["created_at"] is not None
        assert connection.scalar(
            text(
                "SELECT previous_value IS NULL AND corrected_value IS NOT NULL "
                "FROM correction_events"
            )
        )
        for old in prior.sorted_tables:
            assert connection.execute(select(old)).all() == before[old.name]
    command.downgrade(config, "20261022_0016")
    assert "correction_events" not in inspect(engine).get_table_names()
    if schema is not None:
        assert inventory(engine) == schema
    with engine.connect() as connection:
        for old in prior.sorted_tables:
            assert connection.execute(select(old)).all() == before[old.name]
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(select(CorrectionEvent)).all() == []


def test_sqlite_corrections_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'corrections.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_corrections_roundtrip(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        roundtrip(engine)
