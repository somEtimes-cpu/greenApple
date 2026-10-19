"""Additive schema, same-ledger ownership and receipt JSON integrity."""

from typing import Any
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, insert, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_evidence_schema_postgres import bundle, evidence_session
from test_payment_method_schema_postgres import owned_database

from alembic import command
from app.db.base import Base
from app.models import DocumentExtractionRecord as R
from app.models import EvidenceBundle

__all__ = ["evidence_session"]


def values() -> dict[str, Any]:
    return dict(
        id=uuid4(),
        processing_run_id=uuid4(),
        provider="mock",
        model_name="fixture",
        model_version="1",
        extraction_version="1",
        raw_output={},
        normalized_output={},
    )


def test_extraction_migration_preserves_evidence_and_roundtrips(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261018_0011")
        with Session(engine) as session, session.begin():
            user, ledger = owner(session)
            bundle_id = bundle(session, user_id=user, ledger_id=ledger)
        with engine.connect() as connection:
            before = connection.execute(select(EvidenceBundle)).all()
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        with engine.begin() as connection:
            assert connection.execute(select(EvidenceBundle)).all() == before
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
            connection.execute(
                insert(R).values(
                    **values(),
                    ledger_id=ledger,
                    evidence_bundle_id=bundle_id,
                )
            )
        command.downgrade(config, "20261018_0011")
        assert "document_extractions" not in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.execute(select(EvidenceBundle)).all() == before
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert connection.execute(select(EvidenceBundle)).all() == before


def test_composite_fk_unique_runs_and_no_cascade(evidence_session: Session) -> None:
    session = evidence_session
    user, ledger = owner(session)
    _, other = owner(session)
    bundle_id = bundle(session, user_id=user, ledger_id=ledger)
    row = dict(**values(), ledger_id=ledger, evidence_bundle_id=bundle_id)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(insert(R).values({**row, "ledger_id": other}))
    session.execute(insert(R).values(row))
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(insert(R).values({**row, "id": uuid4()}))
    session.execute(
        insert(R).values({**row, "id": uuid4(), "processing_run_id": uuid4()})
    )
    assert len(list(session.scalars(select(R)))) == 2
    with pytest.raises(IntegrityError), session.begin_nested():
        parent = session.get(EvidenceBundle, bundle_id)
        assert parent is not None
        session.delete(parent)
        session.flush()


@pytest.mark.parametrize(
    "field,value",
    [
        ("provider", " "),
        ("model_name", ""),
        ("extraction_version", " "),
        ("raw_output", []),
        ("normalized_output", "text"),
        ("raw_output", None),
        ("processing_run_id", None),
        ("ledger_id", None),
    ],
)
def test_database_checks_reject_invalid_rows(
    evidence_session: Session,
    field: str,
    value: Any,
) -> None:
    session = evidence_session
    user, ledger = owner(session)
    bundle_id = bundle(session, user_id=user, ledger_id=ledger)
    row = dict(**values(), ledger_id=ledger, evidence_bundle_id=bundle_id)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(insert(R).values({**row, field: value}))
