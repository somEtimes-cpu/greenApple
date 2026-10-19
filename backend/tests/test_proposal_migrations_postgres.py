"""Disposable PostgreSQL migration and structural ownership proofs."""

from datetime import UTC, datetime
from decimal import Decimal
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
from test_extraction_migrations_postgres import values as extraction_values
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import DocumentExtractionRecord, EvidenceBundle
from app.models import TransactionProposal as P

__all__ = ["evidence_session"]


def values() -> dict[str, Any]:
    return dict(
        id=uuid4(), origin="evidence", status="pending", normalized_candidate={}
    )


def test_upgrade_downgrade_preserves_extraction_and_exact_prior_schema(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261018_0012")
        with Session(engine) as session, session.begin():
            user, ledger = owner(session)
            bundle_id = bundle(session, user_id=user, ledger_id=ledger)
            extraction = DocumentExtractionRecord(
                **extraction_values(), ledger_id=ledger, evidence_bundle_id=bundle_id
            )
            session.add(extraction)
            session.flush()
            extraction_id = extraction.id
        before_schema = inventory(engine)
        with engine.connect() as connection:
            before = [
                connection.execute(select(m)).all()
                for m in (EvidenceBundle, DocumentExtractionRecord)
            ]
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        with engine.begin() as connection:
            assert (
                compare_metadata(MigrationContext.configure(connection), Base.metadata)
                == []
            )
            connection.execute(
                insert(P).values(
                    **values(),
                    ledger_id=ledger,
                    evidence_bundle_id=bundle_id,
                    document_extraction_id=extraction_id,
                )
            )
        command.downgrade(config, "20261018_0012")
        assert "transaction_proposals" not in inspect(engine).get_table_names()
        assert inventory(engine) == before_schema
        with engine.connect() as connection:
            assert [
                connection.execute(select(m)).all()
                for m in (EvidenceBundle, DocumentExtractionRecord)
            ] == before
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert [
                connection.execute(select(m)).all()
                for m in (EvidenceBundle, DocumentExtractionRecord)
            ] == before


def test_same_ledger_fks_and_pending_uniqueness(evidence_session: Session) -> None:
    session = evidence_session
    user, ledger = owner(session)
    other_user, other = owner(session)
    bundle_id = bundle(session, user_id=user, ledger_id=ledger)
    other_bundle = bundle(session, user_id=other_user, ledger_id=other)
    extraction = DocumentExtractionRecord(
        **extraction_values(), ledger_id=other, evidence_bundle_id=other_bundle
    )
    session.add(extraction)
    session.flush()
    row = dict(**values(), ledger_id=ledger, evidence_bundle_id=bundle_id)
    for changes in (
        {"ledger_id": other},
        {"document_extraction_id": extraction.id},
        {"ledger_id": uuid4(), "evidence_bundle_id": None},
    ):
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(insert(P).values({**row, **changes}))
    session.execute(insert(P).values(row))
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(insert(P).values({**row, "id": uuid4()}))
    session.execute(insert(P).values({**row, "id": uuid4(), "status": "superseded"}))
    # NULL bundle is permitted for the specified future origins.
    session.execute(
        insert(P).values({**values(), "ledger_id": ledger, "origin": "manual_assist"})
    )
    parent = session.get(EvidenceBundle, bundle_id)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.delete(parent)
        session.flush()


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "unknown"},
        {"origin": "unknown"},
        {"overall_confidence": Decimal("-0.0001")},
        {"overall_confidence": Decimal("1.0001")},
        {"overall_confidence": Decimal("NaN")},
        {"status": "accepted"},
        {"status": "rejected"},
        {"accepted_at": datetime.now(UTC)},
        {"rejected_at": datetime.now(UTC)},
        {"normalized_candidate": []},
        {"raw_model_output": "x" * (4 * 1024 * 1024)},
        {"normalized_candidate": {"text": "x" * (4 * 1024 * 1024)}},
    ],
    ids=[
        "status",
        "origin",
        "negative",
        "above-one",
        "nan",
        "accepted-missing",
        "rejected-missing",
        "accepted-pending",
        "rejected-pending",
        "candidate-array",
        "raw-size",
        "candidate-size",
    ],
)
def test_constraints(evidence_session: Session, changes: dict[str, Any]) -> None:
    session = evidence_session
    _, ledger = owner(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(insert(P).values({**values(), "ledger_id": ledger, **changes}))


@pytest.mark.parametrize("status", ["pending", "accepted", "rejected", "superseded"])
def test_valid_timestamps(evidence_session: Session, status: str) -> None:
    _, ledger = owner(evidence_session)
    evidence_session.execute(
        insert(P).values(
            **{**values(), "status": status},
            ledger_id=ledger,
            overall_confidence=Decimal("1.0000"),
            accepted_at=datetime.now(UTC) if status == "accepted" else None,
            rejected_at=datetime.now(UTC) if status == "rejected" else None,
        )
    )
