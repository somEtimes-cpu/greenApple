"""Populated additive schema round trips and same-ledger structural fences."""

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
    select,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_evidence_schema_postgres import bundle, file
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import Merchant, Transaction, TransactionItem, TransactionItemSource


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261031_0017")
    old = Table("transactions", MetaData(), autoload_with=engine)
    for column in ("id", "ledger_id", "created_by_user_id"):
        old.c[column].type = Transaction.__table__.c[column].type
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        _, other = owner(session)
        bundle_id = bundle(session, user_id=actor, ledger_id=ledger)
        file_id = file(session, ledger_id=ledger, bundle_id=bundle_id, order=0)
        transaction_id = uuid4()
        session.execute(
            insert(old).values(
                id=transaction_id,
                ledger_id=ledger,
                created_by_user_id=actor,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("0.3333"),
                currency="USD",
                occurred_on=date(2026, 10, 31),
                merchant_display_name="Synthetic preserved name",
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
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
        assert conn.scalar(select(Transaction.merchant_id)) is None
        assert conn.scalar(select(Merchant.id)) is None
        merchant = uuid4()
        conn.execute(
            insert(Merchant).values(
                id=merchant,
                ledger_id=ledger,
                canonical_name="Synthetic",
                normalized_name="synthetic",
            )
        )
        foreign = uuid4()
        conn.execute(
            insert(Merchant).values(
                id=foreign,
                ledger_id=other,
                canonical_name="Synthetic",
                normalized_name="synthetic",
            )
        )
        with pytest.raises(DBAPIError), conn.begin_nested():
            conn.execute(
                update(Transaction)
                .where(Transaction.id == transaction_id)
                .values(merchant_id=foreign)
            )
        conn.execute(
            update(Transaction)
            .where(Transaction.id == transaction_id)
            .values(merchant_id=merchant)
        )
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            transaction_id=transaction_id,
            item_order=0,
            raw_description="Synthetic item",
            quantity=Decimal("0.3333"),
        )
        for invalid in (
            {"ledger_id": other},
            {"category_id": uuid4()},
            {"item_order": -1},
        ):
            with pytest.raises(DBAPIError), conn.begin_nested():
                conn.execute(insert(TransactionItem).values(values | invalid))
        conn.execute(insert(TransactionItem).values(values))
        conn.execute(
            insert(TransactionItemSource).values(
                id=uuid4(),
                transaction_item_id=values["id"],
                evidence_file_id=file_id,
                extraction_confidence=Decimal("0.9"),
            )
        )
        assert conn.scalar(select(TransactionItem.quantity)) == Decimal("0.3333")
    command.downgrade(config, "20261031_0017")
    assert not {"merchants", "transaction_items", "transaction_item_sources"} & set(
        inspect(engine).get_table_names()
    )
    if schema is not None:
        assert inventory(engine) == schema
    with engine.connect() as conn:
        for table in prior.sorted_tables:
            assert conn.execute(select(table)).all() == before[table.name]
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.scalar(select(Transaction.merchant_id)) is None


def test_sqlite_merchants_items_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'merchants.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_merchants_items_roundtrip(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        roundtrip(engine)
