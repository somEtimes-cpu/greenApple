"""Acceptance provenance expands safely and constrains tenant/duplicate writes."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, Table, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_evidence_schema_postgres import evidence_session
from test_payment_method_schema_postgres import inventory, owned_database
from test_proposal_migrations_postgres import values
from transaction_support import table_snapshot_rows

from alembic import command
from app.db.base import Base
from app.models import Transaction, TransactionProposal

__all__ = ["evidence_session"]


def test_accept_provenance_upgrade_downgrade_preserves_money(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261019_0013")
        prior = Table("transactions", MetaData(), autoload_with=engine)
        with Session(engine) as session, session.begin():
            user, ledger = owner(session)
            proposal = uuid4()
            session.execute(
                insert(TransactionProposal).values(
                    **{**values(), "id": proposal}, ledger_id=ledger
                )
            )
            for _ in range(2):
                session.execute(
                    insert(prior).values(
                        id=uuid4(),
                        ledger_id=ledger,
                        created_by_user_id=user,
                        direction="outflow",
                        transaction_kind="purchase",
                        amount=Decimal("4.1234"),
                        currency="USD",
                        occurred_on=date(2026, 10, 19),
                    )
                )
        schema_before = inventory(engine)
        with engine.connect() as conn:
            rows_before = conn.execute(select(prior).order_by(prior.c.id)).all()
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        with engine.begin() as conn:
            assert (
                compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
            )
            assert conn.execute(select(prior).order_by(prior.c.id)).all() == rows_before
            assert list(conn.scalars(select(Transaction.created_from_proposal_id))) == [
                None,
                None,
            ]
            before_provenance = table_snapshot_rows(conn, "transactions")
            conn.execute(
                update(Transaction)
                .where(Transaction.id == rows_before[0].id)
                .values(created_from_proposal_id=proposal)
            )
            after_provenance = table_snapshot_rows(conn, "transactions")
            assert after_provenance != before_provenance
            assert after_provenance[0].created_from_proposal_id == proposal
        command.downgrade(config, "20261019_0013")
        assert inventory(engine) == schema_before
        with engine.connect() as conn:
            assert conn.execute(select(prior).order_by(prior.c.id)).all() == rows_before
            assert conn.scalar(select(TransactionProposal.id)) == proposal
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert conn.execute(select(prior).order_by(prior.c.id)).all() == rows_before
            assert (
                compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
            )


def test_provenance_same_ledger_fk_and_partial_uniqueness(
    evidence_session: Session,
) -> None:
    session = evidence_session
    user, ledger = owner(session)
    _, other = owner(session)
    proposal = uuid4()
    session.execute(
        insert(TransactionProposal).values(
            **{**values(), "id": proposal}, ledger_id=other
        )
    )
    row = dict(
        ledger_id=ledger,
        created_by_user_id=user,
        direction="outflow",
        transaction_kind="purchase",
        amount=Decimal("4.1234"),
        currency="USD",
        occurred_on=date(2026, 10, 19),
    )
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            insert(Transaction).values(
                id=uuid4(), **row, created_from_proposal_id=proposal
            )
        )
    session.execute(
        update(TransactionProposal)
        .where(TransactionProposal.id == proposal)
        .values(ledger_id=ledger)
    )
    session.execute(
        insert(Transaction).values(id=uuid4(), **row, created_from_proposal_id=proposal)
    )
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            insert(Transaction).values(
                id=uuid4(), **row, created_from_proposal_id=proposal
            )
        )
    for _ in range(2):
        session.execute(insert(Transaction).values(id=uuid4(), **row))
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            insert(Transaction).values(
                id=uuid4(), **row, created_from_proposal_id=uuid4()
            )
        )
