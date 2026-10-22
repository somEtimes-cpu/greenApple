"""Populated predecessor survives PostgreSQL/SQLite telemetry upgrade and rollback."""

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
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import TransactionProposal as P

FIELDS = ("prompt_tokens", "output_tokens", "thinking_tokens")


def migration_roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261019_0014")
    prior = Table("transaction_proposals", MetaData(), autoload_with=engine)
    with Session(engine) as session, session.begin():
        _, ledger = owner(session)
        session.execute(
            insert(P).values(
                id=uuid4(),
                ledger_id=ledger,
                origin="manual_assist",
                status="pending",
                normalized_candidate={"amount": "4.1234"},
                raw_model_output={"synthetic": True},
            )
        )
    with engine.connect() as connection:
        before = connection.execute(select(prior)).all()
    prior_inventory = inventory(engine) if engine.dialect.name == "postgresql" else None
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    columns = {
        column["name"]: column
        for column in inspect(engine).get_columns("transaction_proposals")
    }
    assert all(columns[name]["nullable"] for name in FIELDS)
    with engine.begin() as connection:
        assert connection.execute(select(prior)).all() == before
        assert connection.execute(
            select(*(getattr(P, name) for name in FIELDS))
        ).one() == (None, None, None)
        if engine.dialect.name == "postgresql":
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
        # Old-version writes omit the new columns during mixed-version rollout.
        connection.execute(
            insert(P).values(
                id=uuid4(),
                ledger_id=ledger,
                origin="manual_assist",
                status="pending",
                normalized_candidate={"amount": "0"},
            )
        )
        connection.execute(
            update(P).values(prompt_tokens=10, output_tokens=0, thinking_tokens=2)
        )
        assert connection.execute(
            select(*(getattr(P, name) for name in FIELDS))
        ).tuples().all() == [(10, 0, 2), (10, 0, 2)]
        for field in FIELDS:
            for value in (-1, 2_147_483_648):
                with pytest.raises(DBAPIError), connection.begin_nested():
                    connection.execute(update(P).values({field: value}))
        before_down = connection.execute(select(prior).order_by(prior.c.id)).all()
    command.downgrade(config, "20261019_0014")
    assert set(FIELDS).isdisjoint(
        column["name"]
        for column in inspect(engine).get_columns("transaction_proposals")
    )
    if prior_inventory is not None:
        assert inventory(engine) == prior_inventory
    with engine.connect() as connection:
        assert (
            connection.execute(select(prior).order_by(prior.c.id)).all() == before_down
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert (
            connection.execute(select(prior).order_by(prior.c.id)).all() == before_down
        )
        assert connection.execute(
            select(*(getattr(P, name) for name in FIELDS))
        ).tuples().all() == [(None, None, None), (None, None, None)]


def test_sqlite_populated_usage_migration(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'usage.sqlite'}")
    try:
        migration_roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_populated_usage_migration(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        migration_roundtrip(engine)
