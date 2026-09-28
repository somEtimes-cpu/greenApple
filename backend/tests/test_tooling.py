"""Verify the installed database toolchain without an external database."""

from alembic.migration import MigrationContext
from sqlalchemy import create_engine


def test_postgresql_toolchain_loads_without_connecting() -> None:
    # Engine creation loads the psycopg DBAPI; it does not open a connection.
    engine = create_engine("postgresql+psycopg://")
    try:
        assert engine.dialect.driver == "psycopg"
        context = MigrationContext.configure(dialect=engine.dialect)
        assert context.dialect.name == "postgresql"
        assert context.impl.transactional_ddl
    finally:
        engine.dispose()
