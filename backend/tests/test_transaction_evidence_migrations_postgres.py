from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, delete, insert, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import EvidenceBundle, Transaction, TransactionEvidence


def test_link_migration_preserves_parents_and_enforces_structure(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261018_0008")
        with Session(engine) as session, session.begin():
            user, ledger = owner(session)
            other_user, other_ledger = owner(session)
            tx = Transaction(
                ledger_id=ledger,
                created_by_user_id=user,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("0.0000"),
                currency="USD",
                occurred_on=date(2026, 10, 18),
            )
            bundle_id = uuid4()
            session.execute(
                insert(EvidenceBundle).values(
                    id=bundle_id,
                    ledger_id=ledger,
                    created_by_user_id=user,
                    source_type="other",
                )
            )
            other_tx = Transaction(
                ledger_id=other_ledger,
                created_by_user_id=other_user,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("0.0000"),
                currency="USD",
                occurred_on=date(2026, 10, 18),
            )
            other_bundle_id = uuid4()
            session.execute(
                insert(EvidenceBundle).values(
                    id=other_bundle_id,
                    ledger_id=other_ledger,
                    created_by_user_id=other_user,
                    source_type="other",
                )
            )
            session.add_all([tx, other_tx])
            session.flush()
            tx_id, other_tx_id = (
                tx.id,
                other_tx.id,
            )
        names = sorted(set(inspect(engine).get_table_names()) - {"alembic_version"})

        def rows() -> list[list[object]]:
            with engine.connect() as conn:
                return [
                    list(
                        conn.execute(
                            select(
                                *(
                                    column
                                    for column in Base.metadata.tables[name].columns
                                    if column.name
                                    not in {
                                        "preprocessing_failure_code",
                                        "processing_run_id",
                                    }
                                )
                            ).order_by(*Base.metadata.tables[name].primary_key)
                        )
                    )
                    for name in names
                ]

        before, schema = rows(), inventory(engine)
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert rows() == before
        with engine.connect() as conn:
            assert (
                compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
            )
        for transaction_id, evidence_bundle_id, relation in (
            (tx_id, other_bundle_id, "supports"),
            (other_tx_id, bundle_id, "supports"),
            (tx_id, bundle_id, "other"),
        ):
            with engine.begin() as conn, pytest.raises(IntegrityError):
                conn.execute(
                    insert(TransactionEvidence).values(
                        ledger_id=ledger,
                        transaction_id=transaction_id,
                        evidence_bundle_id=evidence_bundle_id,
                        relation_type=relation,
                    )
                )
        values = dict(
            ledger_id=ledger, transaction_id=tx_id, evidence_bundle_id=bundle_id
        )
        with engine.begin() as conn:
            conn.execute(insert(TransactionEvidence).values(**values))
        with engine.begin() as conn, pytest.raises(IntegrityError):
            conn.execute(insert(TransactionEvidence).values(**values))
        for parent, key in ((Transaction, tx_id), (EvidenceBundle, bundle_id)):
            with engine.begin() as conn, pytest.raises(IntegrityError):
                conn.execute(delete(parent).where(parent.id == key))
        command.downgrade(config, "20261018_0008")
        assert rows() == before and inventory(engine) == schema
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert list(conn.execute(select(TransactionEvidence))) == []
        assert rows() == before
