"""Additive failure metadata preserves existing evidence and checks stable codes."""

from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import owned_database

from alembic import command
from app.db.base import Base


def test_file_failure_migration_is_additive_reversible_and_constrained(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261018_0009")
        with Session(engine) as session, session.begin():
            user, ledger = owner(session)
        bundle, file = uuid4(), uuid4()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO evidence_bundles "
                    "(id, ledger_id, created_by_user_id, source_type) "
                    "VALUES (:id,:ledger,:user,'other')"
                ),
                {"id": bundle, "ledger": ledger, "user": user},
            )
            connection.execute(
                text(
                    "INSERT INTO evidence_files "
                    "(id,ledger_id,evidence_bundle_id,file_order,media_type,sha256,"
                    "byte_size_original,original_storage_key) "
                    "VALUES (:id,:ledger,:bundle,0,'image/png',:sha,3,'synthetic-key')"
                ),
                {"id": file, "ledger": ledger, "bundle": bundle, "sha": "a" * 64},
            )

        def snapshot() -> object:
            with engine.connect() as connection:
                return connection.execute(
                    text(
                        "SELECT id,ledger_id,evidence_bundle_id,original_storage_key,"
                        "sha256,byte_size_original FROM evidence_files"
                    )
                ).all()

        before = snapshot()
        command.upgrade(config, "head")
        assert snapshot() == before
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text("SELECT preprocessing_failure_code FROM evidence_files")
                )
                is None
            )
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
        with engine.begin() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "UPDATE evidence_files "
                    "SET preprocessing_failure_code='private arbitrary text'"
                )
            )
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE evidence_files "
                    "SET preprocessing_failure_code='invalid_content'"
                )
            )
        command.downgrade(config, "20261018_0009")
        assert snapshot() == before
        assert "preprocessing_failure_code" not in {
            column["name"] for column in inspect(engine).get_columns("evidence_files")
        }
        command.upgrade(config, "head")
        assert snapshot() == before
