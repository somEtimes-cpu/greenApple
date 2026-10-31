"""Populated PostgreSQL/SQLite migration, structural fences, exact rollback."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, create_engine, insert, inspect, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import Transaction, TransactionRelation


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261101_0019")
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        other_actor, other = owner(session)
        a, b, foreign = uuid4(), uuid4(), uuid4()
        for key, ledger_id, user_id in (
            (a, ledger, actor),
            (b, ledger, actor),
            (foreign, other, other_actor),
        ):
            session.execute(
                insert(Transaction).values(
                    id=key,
                    ledger_id=ledger_id,
                    created_by_user_id=user_id,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("15"),
                    currency="USD",
                    occurred_on=date(2026, 11, 1),
                    notes="Synthetic preserved transaction",
                )
            )
    prior = MetaData()
    prior.reflect(engine)
    prior.remove(prior.tables["alembic_version"])
    with engine.connect() as conn:
        before = {
            table.name: conn.execute(select(table)).all()
            for table in prior.sorted_tables
        }
    schema = inventory(engine) if engine.dialect.name == "postgresql" else None
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        else:
            assert (
                compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
            )
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            from_transaction_id=a,
            to_transaction_id=b,
            relation_type="related_to",
            amount=Decimal("0.0001"),
            created_by_user_id=actor,
        )
        for invalid in (
            {"ledger_id": None},
            {"ledger_id": other},
            {"from_transaction_id": foreign},
            {"to_transaction_id": foreign},
            {"from_transaction_id": b},
            {"relation_type": "reimbursement"},
            {"amount": Decimal("0")},
            {"amount": Decimal("-1")},
            {"confidence": Decimal("1.0001")},
            {"created_by_user_id": uuid4()},
            {"created_by_user_id": None},
        ):
            with pytest.raises((DBAPIError, ValueError)), conn.begin_nested():
                # Raw Numeric binding exercises the CHECK instead of the typed writer.
                raw = Base.metadata.tables["transaction_relations"].to_metadata(
                    MetaData()
                )
                from sqlalchemy import Numeric

                raw.c.amount.type = Numeric(19, 4)
                conn.execute(insert(raw).values(values | invalid))
        conn.execute(insert(TransactionRelation).values(values))
        row = conn.execute(select(TransactionRelation)).mappings().one()
        assert row["amount"] == Decimal("0.0001") and row["confidence"] is None
        assert not row["user_confirmed"] and row["created_at"] is not None
        with pytest.raises(DBAPIError), conn.begin_nested():
            conn.execute(insert(TransactionRelation).values(values | {"id": uuid4()}))
        conn.execute(
            insert(TransactionRelation).values(
                values
                | {
                    "id": uuid4(),
                    "relation_type": "duplicate_of",
                    "amount": None,
                }
            )
        )
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
    command.downgrade(config, "20261101_0019")
    assert "transaction_relations" not in inspect(engine).get_table_names()
    if schema is not None:
        assert inventory(engine) == schema
    with engine.connect() as conn:
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(select(TransactionRelation)).all() == []


def test_sqlite_relation_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'relations.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_relation_roundtrip(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        roundtrip(engine)
