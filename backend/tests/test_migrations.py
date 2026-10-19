from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command


def test_initial_migration_upgrades_and_downgrades_sqlite(tmp_path: Path) -> None:
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    database_url = f"sqlite:///{tmp_path / 'migration.sqlite'}"
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    try:
        assert "created_from_proposal_id" in {
            column["name"] for column in inspect(engine).get_columns("transactions")
        }
        command.downgrade(config, "20261019_0013")
        assert "created_from_proposal_id" not in {
            column["name"] for column in inspect(engine).get_columns("transactions")
        }
        command.upgrade(config, "head")
        assert {
            "users",
            "ledgers",
            "ledger_memberships",
            "categories",
            "payment_methods",
            "transactions",
            "transaction_allocations",
            "audit_events",
            "monthly_targets",
            "evidence_bundles",
            "evidence_files",
            "transaction_evidence",
        }.issubset(inspect(engine).get_table_names())
        assert any(
            index["column_names"] == ["user_id"]
            for index in inspect(engine).get_indexes("ledger_memberships")
        )
        command.downgrade(config, "base")
        assert not {
            "users",
            "ledgers",
            "ledger_memberships",
            "categories",
            "payment_methods",
            "transactions",
            "transaction_allocations",
            "audit_events",
            "monthly_targets",
            "evidence_bundles",
            "evidence_files",
            "transaction_evidence",
        }.intersection(inspect(engine).get_table_names())
    finally:
        engine.dispose()
