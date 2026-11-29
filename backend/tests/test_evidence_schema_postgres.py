from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_categories_postgres import owner

from app import models


@pytest.fixture
def evidence_session(postgres_engine: Engine) -> Iterator[Session]:
    assert {"evidence_bundles", "evidence_files"}.issubset(
        inspect(postgres_engine).get_table_names()
    ), "Evidence migration must exist"
    with Session(postgres_engine) as session, session.begin():
        yield session
        session.rollback()


def bundle(session: Session, *, user_id: UUID, ledger_id: UUID) -> UUID:
    row = models.EvidenceBundle(
        ledger_id=ledger_id, created_by_user_id=user_id, source_type="receipt_photo"
    )
    session.add(row)
    session.flush()
    return row.id


def file(session: Session, *, ledger_id: UUID, bundle_id: UUID, order: int) -> UUID:
    # Only the columns set here, so migration tests can insert into older schemas.
    file_id = uuid4()
    session.execute(
        insert(models.EvidenceFile).values(
            id=file_id,
            ledger_id=ledger_id,
            evidence_bundle_id=bundle_id,
            file_order=order,
            media_type="image/png",
            sha256="a" * 64,
            byte_size_original=42,
        )
    )
    return file_id


def test_defaults_and_optional_derivatives(evidence_session: Session) -> None:
    session = evidence_session
    user_id, ledger_id = owner(session)
    bundle_id = bundle(session, user_id=user_id, ledger_id=ledger_id)
    file_id = file(session, ledger_id=ledger_id, bundle_id=bundle_id, order=0)
    parent = session.get(models.EvidenceBundle, bundle_id)
    child = session.get(models.EvidenceFile, file_id)
    assert parent is not None and child is not None
    assert parent.status == "uploaded" and parent.created_by_user_id == user_id
    assert parent.id.version == 4 and child.id.version == 4
    for row in (parent, child):
        assert row.created_at.utcoffset() is not None
        assert row.updated_at.utcoffset() is not None
    assert parent.processing_started_at is None
    assert parent.processing_completed_at is None
    assert child.original_storage_key is None
    assert child.archival_storage_key is None
    assert child.processing_storage_key is None
    assert child.thumbnail_storage_key is None
    assert child.original_filename is None and child.byte_size_original == 42


def test_order_unique_per_bundle_and_staged_reorder(evidence_session: Session) -> None:
    session = evidence_session
    user_id, ledger_id = owner(session)
    first = bundle(session, user_id=user_id, ledger_id=ledger_id)
    second = bundle(session, user_id=user_id, ledger_id=ledger_id)
    a = file(session, ledger_id=ledger_id, bundle_id=first, order=0)
    b = file(session, ledger_id=ledger_id, bundle_id=first, order=1)
    file(session, ledger_id=ledger_id, bundle_id=second, order=0)
    with pytest.raises(DBAPIError) as caught, session.begin_nested():
        file(session, ledger_id=ledger_id, bundle_id=first, order=0)
    assert getattr(caught.value.orig, "sqlstate", None) == "23505"
    assert (
        getattr(getattr(caught.value.orig, "diag", None), "constraint_name", None)
        == "uq_evidence_files_bundle_order"
    )
    # A later reorder writer locks the parent and uses a vacant temporary slot.
    session.execute(
        text("SELECT id FROM evidence_bundles WHERE id=:id FOR UPDATE"), {"id": first}
    )
    for key, position in ((a, 2), (b, 0), (a, 1)):
        session.execute(
            text("UPDATE evidence_files SET file_order=:position WHERE id=:id"),
            {"id": key, "position": position},
        )
    assert list(
        session.scalars(
            text(
                "SELECT id FROM evidence_files WHERE evidence_bundle_id=:id "
                "ORDER BY file_order"
            ),
            {"id": first},
        )
    ) == [b, a]


@pytest.mark.parametrize(
    "column,value,state",
    [
        ("file_order", -1, "23514"),
        ("sha256", "g" * 64, "23514"),
        ("sha256", "A" * 64, "23514"),
        ("sha256", "a" * 63, "23514"),
        ("byte_size_original", -1, "23514"),
        ("byte_size_original", None, "23502"),
        ("byte_size_archival", -1, "23514"),
        ("byte_size_processing", -1, "23514"),
        ("source_width", 0, "23514"),
        ("source_height", -1, "23514"),
        ("media_type", " ", "23514"),
    ],
)
def test_file_metadata_constraints(
    evidence_session: Session, column: str, value: object, state: str
) -> None:
    session = evidence_session
    user_id, ledger_id = owner(session)
    bundle_id = bundle(session, user_id=user_id, ledger_id=ledger_id)
    key = file(session, ledger_id=ledger_id, bundle_id=bundle_id, order=0)
    with pytest.raises(DBAPIError) as caught, session.begin_nested():
        session.execute(
            text(f"UPDATE evidence_files SET {column}=:value WHERE id=:id"),
            {"value": value, "id": key},
        )
    assert getattr(caught.value.orig, "sqlstate", None) == state


def test_ledger_foreign_keys_block_insert_and_moves(evidence_session: Session) -> None:
    session = evidence_session
    user_id, ledger_id = owner(session)
    other_user, other_ledger = owner(session)
    first = bundle(session, user_id=user_id, ledger_id=ledger_id)
    second = bundle(session, user_id=other_user, ledger_id=other_ledger)
    key = file(session, ledger_id=ledger_id, bundle_id=first, order=0)
    with pytest.raises(DBAPIError) as caught, session.begin_nested():
        file(session, ledger_id=ledger_id, bundle_id=second, order=1)
    assert getattr(caught.value.orig, "sqlstate", None) == "23503"
    for statement, values in [
        (
            "UPDATE evidence_files SET evidence_bundle_id=:value WHERE id=:id",
            {"value": second, "id": key},
        ),
        (
            "UPDATE evidence_files SET ledger_id=:value WHERE id=:id",
            {"value": other_ledger, "id": key},
        ),
        (
            "UPDATE evidence_bundles SET ledger_id=:value WHERE id=:id",
            {"value": other_ledger, "id": first},
        ),
        (
            "UPDATE evidence_bundles SET ledger_id=:value WHERE id=:id",
            {"value": uuid4(), "id": second},
        ),
        (
            "UPDATE evidence_bundles SET created_by_user_id=:value WHERE id=:id",
            {"value": uuid4(), "id": second},
        ),
        ("DELETE FROM evidence_bundles WHERE id=:id", {"id": first}),
    ]:
        with pytest.raises(DBAPIError) as caught, session.begin_nested():
            session.execute(text(statement), values)
        assert getattr(caught.value.orig, "sqlstate", None) == "23503"
    with pytest.raises(DBAPIError) as caught, session.begin_nested():
        session.execute(
            text("UPDATE evidence_bundles SET status='not-a-status' WHERE id=:id"),
            {"id": first},
        )
    assert getattr(caught.value.orig, "sqlstate", None) == "23514"


def test_bundle_source_nonblank(evidence_session: Session) -> None:
    session = evidence_session
    user_id, ledger_id = owner(session)
    key = bundle(session, user_id=user_id, ledger_id=ledger_id)
    with pytest.raises(DBAPIError) as caught, session.begin_nested():
        session.execute(
            text("UPDATE evidence_bundles SET source_type=' ' WHERE id=:id"),
            {"id": key},
        )
    assert getattr(caught.value.orig, "sqlstate", None) == "23514"
