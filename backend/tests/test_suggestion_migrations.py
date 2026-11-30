"""Additive schema, composite tenant fences and refusal to discard dismissal data."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, create_engine, delete, insert, inspect, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema
from test_categories_postgres import owner

from alembic import command
from app.db.base import Base
from app.models import ReimbursementGroup, SuggestionDismissal, Transaction


def roundtrip(engine: Engine) -> None:
    config = migration_config(engine)
    command.upgrade(config, "20261101_0023")
    with Session(engine) as session, session.begin():
        user, ledger = owner(session)
        foreign_user, foreign_ledger = owner(session)
        source, target, foreign = uuid4(), uuid4(), uuid4()
        for key, actor, scope in (
            (source, user, ledger),
            (target, user, ledger),
            (foreign, foreign_user, foreign_ledger),
        ):
            session.execute(
                insert(Transaction).values(
                    id=key,
                    created_by_user_id=actor,
                    ledger_id=scope,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal("15.0001"),
                    currency="USD",
                    occurred_on=date(2026, 11, 1),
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
        values = dict(
            id=uuid4(),
            ledger_id=ledger,
            transaction_id=source,
            kind="refund",
            candidate_id=target,
            candidate_transaction_id=target,
        )
        for invalid in (
            dict(ledger_id=foreign_ledger),
            dict(transaction_id=foreign),
            dict(candidate_id=foreign, candidate_transaction_id=foreign),
            dict(candidate_id=uuid4()),
            dict(kind="other"),
            dict(candidate_transaction_id=None),
            dict(candidate_id=source, candidate_transaction_id=source),
        ):
            with pytest.raises(DBAPIError), connection.begin_nested():
                connection.execute(insert(SuggestionDismissal).values(values | invalid))
        connection.execute(insert(SuggestionDismissal).values(values))
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                insert(SuggestionDismissal).values(values | {"id": uuid4()})
            )
        foreign_group = uuid4()
        connection.execute(
            insert(ReimbursementGroup).values(
                id=foreign_group,
                ledger_id=foreign_ledger,
                created_by_user_id=foreign_user,
                name="Other claim",
                currency="USD",
            )
        )
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                insert(SuggestionDismissal).values(
                    values
                    | dict(
                        id=uuid4(),
                        kind="reimbursement_group",
                        candidate_id=foreign_group,
                        candidate_transaction_id=None,
                        candidate_group_id=foreign_group,
                    )
                )
            )
        connection.execute(delete(ReimbursementGroup))
        for table in prior.sorted_tables:
            assert connection.execute(select(table)).all() == before[table.name]
    with pytest.raises(RuntimeError, match="prevents downgrade"):
        command.downgrade(config, "20261101_0023")
    with engine.begin() as connection:
        connection.execute(delete(SuggestionDismissal))
    command.downgrade(config, "20261101_0023")
    assert "suggestion_dismissals" not in inspect(engine).get_table_names()
    assert "submitted_at" not in {
        column["name"] for column in inspect(engine).get_columns("reimbursement_groups")
    }
    with engine.connect() as connection:
        for table in prior.sorted_tables:
            assert connection.execute(select(table)).all() == before[table.name]
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(
            insert(ReimbursementGroup).values(
                ledger_id=ledger,
                created_by_user_id=user,
                name="Submitted claim",
                currency="USD",
                submitted_at=datetime.now(UTC),
            )
        )
    with pytest.raises(RuntimeError, match="prevents downgrade"):
        command.downgrade(config, "20261101_0023")


def test_sqlite_suggestion_migration(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'suggestions.sqlite'}")
    try:
        roundtrip(engine)
    finally:
        engine.dispose()


def test_postgres_suggestion_migration(postgres_engine: Engine) -> None:
    schema = "greenapple_suggestions_" + uuid4().hex
    with postgres_engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(
        postgres_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    )
    try:
        roundtrip(engine)
    finally:
        engine.dispose()
        with postgres_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
