"""The processing fence expands an existing database without rewriting evidence."""

from uuid import uuid4

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import owned_database

from alembic import command
from app.db.base import Base


def test_processing_run_migration_preserves_rows_and_roundtrips(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261018_0010")
        with Session(engine) as session, session.begin():
            user_id, ledger_id = owner(session)
        bundle_id = uuid4()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO evidence_bundles "
                    "(id,ledger_id,created_by_user_id,source_type,status) "
                    "VALUES (:id,:ledger,:user,'other','uploaded')"
                ),
                {"id": bundle_id, "ledger": ledger_id, "user": user_id},
            )

        def snapshot() -> object:
            with engine.connect() as connection:
                return connection.execute(
                    text(
                        "SELECT id,ledger_id,created_by_user_id,source_type,status,"
                        "created_at,updated_at FROM evidence_bundles"
                    )
                ).all()

        before = snapshot()
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert snapshot() == before
        column = next(
            c
            for c in inspect(engine).get_columns("evidence_bundles")
            if c["name"] == "processing_run_id"
        )
        assert column["nullable"] and str(column["type"]) == "UUID"
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text("SELECT processing_run_id FROM evidence_bundles")
                )
                is None
            )
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE evidence_bundles SET processing_run_id=:run"),
                {"run": uuid4()},
            )
        command.downgrade(config, "20261018_0010")
        assert snapshot() == before
        assert "processing_run_id" not in {
            c["name"] for c in inspect(engine).get_columns("evidence_bundles")
        }
        command.upgrade(config, "head")
        assert snapshot() == before
