"""Additive populated PostgreSQL/SQLite round trips and structural tenant fences."""

from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, Table, create_engine, insert, inspect, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import Category, DecisionShadowResult, TransactionProposal


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261021_0015")
    prior = Table("transaction_proposals", MetaData(), autoload_with=engine)
    with Session(engine) as session, session.begin():
        _, ledger = owner(session)
        _, other = owner(session)
        proposal, foreign, category = uuid4(), uuid4(), uuid4()
        for ledger_id, proposal_id in ((ledger, proposal), (other, foreign)):
            session.execute(
                insert(TransactionProposal).values(
                    id=proposal_id,
                    ledger_id=ledger_id,
                    origin="manual_assist",
                    status="pending",
                    normalized_candidate={"amount": "4.1234"},
                    raw_model_output={"synthetic": True},
                )
            )
        session.add(
            Category(
                id=category, ledger_id=other, name="Foreign", direction_scope="both"
            )
        )
    with engine.connect() as connection:
        before = connection.execute(select(prior).order_by(prior.c.id)).all()
    before_schema = inventory(engine) if engine.dialect.name == "postgresql" else None
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        else:
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
        assert connection.execute(select(prior).order_by(prior.c.id)).all() == before
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            proposal_id=proposal,
            model="synthetic-dated",
            status="failed",
            options_count=0,
            truncated=False,
            latency_ms=1,
        )
        for changes in (
            {"proposal_id": foreign},
            {
                "choice_category_id": category,
                "status": "ok",
                "probability": Decimal(1),
                "confidence": Decimal(1),
                "options_count": 2,
                "input_tokens": 0,
                "cost": Decimal(0),
            },
            {"status": "pending"},
            {"status": "ok"},
            {"options_count": 51},
            {"input_tokens": -1},
            {"latency_ms": -1},
            {"cost": -1},
            {"confidence": "1.1"},
            {"probability": "-0.1"},
        ):
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(
                    insert(DecisionShadowResult).values(values | changes)
                )
        connection.execute(insert(DecisionShadowResult).values(values))
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                insert(DecisionShadowResult).values(values | {"id": uuid4()})
            )
    command.downgrade(config, "20261021_0015")
    assert "decision_shadow_results" not in inspect(engine).get_table_names()
    if before_schema is not None:
        assert inventory(engine) == before_schema
    with engine.connect() as connection:
        assert connection.execute(select(prior).order_by(prior.c.id)).all() == before
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(select(prior).order_by(prior.c.id)).all() == before
        assert connection.execute(select(DecisionShadowResult)).all() == []


def test_sqlite_shadow_roundtrip(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'shadow.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_shadow_roundtrip(postgres_engine: Engine) -> None:
    with owned_database(postgres_engine) as engine:
        roundtrip(engine)
