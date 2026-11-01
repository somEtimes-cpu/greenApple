"""Upgrade/down proofs on SQLite and a schema inside the assigned PostgreSQL DB."""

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
    create_engine,
    delete,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner

from alembic import command
from app.db.base import Base
from app.models import Category, Transaction, TransactionItem
from app.models import UserCategoryPreference as Preference


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261101_0020")
    with Session(engine) as session, session.begin():
        actor, ledger = owner(session)
        _, foreign_ledger = owner(session)
        category = Category(
            ledger_id=ledger, name="Synthetic", direction_scope="outflow"
        )
        foreign = Category(
            ledger_id=foreign_ledger, name="Synthetic", direction_scope="outflow"
        )
        session.add_all([category, foreign])
        session.flush()
        category_id, foreign_id = category.id, foreign.id
        transaction_id = uuid4()
        session.execute(
            insert(Transaction).values(
                id=transaction_id,
                ledger_id=ledger,
                created_by_user_id=actor,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("12.3456"),
                currency="USD",
                occurred_on=date(2026, 11, 1),
            )
        )
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    assert "user_category_preferences" in inspect(engine).get_table_names()
    assert "concept_key" in {
        row["name"] for row in inspect(engine).get_columns("transaction_items")
    }
    if engine.dialect.name == "postgresql":
        with engine.connect() as connection:
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
    values = dict(
        id=uuid4(),
        ledger_id=ledger,
        concept_key="skincare",
        preferred_category_id=category_id,
        source="user",
        confidence=Decimal(1),
        created_by_user_id=actor,
    )
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        for changes in (
            {"preferred_category_id": foreign_id},
            {"source": "model"},
            {"confidence": Decimal("1.0001")},
            {"observation_count": -1},
            {"concept_key": "x" * 65},
            {"created_by_user_id": None},
        ):
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(insert(Preference).values(values | changes))
        connection.execute(insert(Preference).values(values))
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(insert(Preference).values(values | {"id": uuid4()}))
    with pytest.raises(RuntimeError, match="Retain schema"):
        command.downgrade(config, "20261101_0020")
    with engine.begin() as connection:
        connection.execute(delete(Preference))
        connection.execute(
            insert(TransactionItem).values(
                id=uuid4(),
                ledger_id=ledger,
                transaction_id=transaction_id,
                item_order=0,
                raw_description="Synthetic",
                concept_key="skincare",
            )
        )
    with pytest.raises(RuntimeError, match="Retain schema"):
        command.downgrade(config, "20261101_0020")
    with engine.begin() as connection:
        connection.execute(update(TransactionItem).values(concept_key=None))
    command.downgrade(config, "20261101_0020")
    with engine.connect() as connection:
        assert connection.scalar(
            select(Transaction.amount).where(Transaction.id == transaction_id)
        ) == Decimal("12.3456")
        assert connection.scalar(text("SELECT count(*) FROM transaction_items")) == 1
    assert "user_category_preferences" not in inspect(engine).get_table_names()
    assert "concept_key" not in {
        row["name"] for row in inspect(engine).get_columns("transaction_items")
    }
    command.downgrade(config, "base")


def test_sqlite_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'preferences.db'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_roundtrip(postgres_engine: Engine) -> None:
    schema = "pei063_" + uuid4().hex
    with postgres_engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        postgres_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    )
    try:
        roundtrip(engine)
    finally:
        engine.dispose()
        with postgres_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
