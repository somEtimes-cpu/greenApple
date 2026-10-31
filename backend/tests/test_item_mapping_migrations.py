"""Populated schema round trips, tenant fences and history-preserving downgrade."""

from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, create_engine, delete, insert, inspect, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import (
    Category,
    CorrectionEvent,
    Merchant,
    MerchantItemMapping,
    Transaction,
)


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261031_0018")
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        _, other = owner(session)
        category = Category(ledger_id=ledger, name="Synthetic", direction_scope="both")
        foreign_category = Category(
            ledger_id=other, name="Synthetic", direction_scope="both"
        )
        merchant = Merchant(
            ledger_id=ledger, canonical_name="Synthetic", normalized_name="synthetic"
        )
        foreign_merchant = Merchant(
            ledger_id=other, canonical_name="Synthetic", normalized_name="synthetic"
        )
        session.add_all([category, foreign_category, merchant, foreign_merchant])
        session.flush()
        category_id, foreign_category_id = category.id, foreign_category.id
        merchant_id, foreign_merchant_id = merchant.id, foreign_merchant.id
        transaction = Transaction(
            ledger_id=ledger,
            created_by_user_id=actor,
            merchant_id=merchant_id,
            merchant_display_name="Synthetic",
            direction="outflow",
            transaction_kind="purchase",
            amount=Decimal("0.3333"),
            currency="USD",
            occurred_on=date(2026, 11, 1),
        )
        session.add(transaction)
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
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
        assert conn.scalar(select(MerchantItemMapping.id)) is None
        descriptor = "synthetic descriptor"
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            merchant_id=merchant_id,
            normalized_descriptor_key=descriptor,
            descriptor_digest=sha256(descriptor.encode()).hexdigest(),
            preferred_category_id=category_id,
            confidence=Decimal("0.5000"),
        )
        invalid_rows: list[dict[str, Any]] = [
            {"merchant_id": foreign_merchant_id},
            {"preferred_category_id": foreign_category_id},
            {"ledger_id": other},
            {"observation_count": 0},
            {"correction_count": -1},
            {"correction_count": 1},
            {"agreeing_observation_count": 0},
            {"agreeing_observation_count": 2},
            {"confidence": Decimal("1.0001")},
        ]
        if engine.dialect.name == "postgresql":
            invalid_rows.append({"descriptor_digest": "0" * 64})
        for invalid in invalid_rows:
            with pytest.raises(DBAPIError), conn.begin_nested():
                conn.execute(insert(MerchantItemMapping).values(values | invalid))
        conn.execute(insert(MerchantItemMapping).values(values))
        with pytest.raises(DBAPIError), conn.begin_nested():
            conn.execute(insert(MerchantItemMapping).values(values | {"id": uuid4()}))
        conn.execute(
            insert(MerchantItemMapping).values(
                values
                | {
                    "id": uuid4(),
                    "ledger_id": other,
                    "merchant_id": foreign_merchant_id,
                    "preferred_category_id": foreign_category_id,
                }
            )
        )
        event_id = uuid4()
        conn.execute(
            insert(CorrectionEvent).values(
                id=event_id,
                ledger_id=ledger,
                user_id=actor,
                entity_type="transaction_item",
                entity_id=uuid4(),
                field_name="category_id",
                previous_value=None,
                corrected_value=str(category_id),
            )
        )
    with pytest.raises(RuntimeError, match="history prevents downgrade"):
        command.downgrade(config, "20261031_0018")
    with engine.begin() as conn:
        assert (
            conn.scalar(
                select(CorrectionEvent.id).where(CorrectionEvent.id == event_id)
            )
            == event_id
        )
        assert len(conn.execute(select(MerchantItemMapping.id)).all()) == 2
        # Synthetic row removal proves the explicit, history-free rollback path.
        conn.execute(delete(CorrectionEvent).where(CorrectionEvent.id == event_id))
    command.downgrade(config, "20261031_0018")
    assert "merchant_item_mappings" not in inspect(engine).get_table_names()
    if schema is not None:
        assert inventory(engine) == schema
    with engine.connect() as conn:
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.scalar(select(MerchantItemMapping.id)) is None


def test_sqlite_item_mapping_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'item_mappings.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_item_mapping_roundtrip(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        roundtrip(engine)
