from hashlib import sha256
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import delete, event
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
from app.evidence_contracts import (
    EvidenceCommitUnknown,
    EvidenceUploadMetadata,
    StoredEvidenceFile,
    UploadedEvidenceBundle,
    UploadedEvidenceFile,
)
from app.evidence_service import persist_uploaded_bundle
from app.models import LedgerMembership
from app.storage import evidence_key

# The shared fixture owns every inserted row and its exact ledger cleanup.
__all__ = ["upload_setup"]


def persist(setup: UploadSetup, session: Session) -> UploadedEvidenceBundle:
    bundle_id, file_id = uuid4(), uuid4()
    return persist_uploaded_bundle(
        session=session,
        access=setup.access,
        bundle_id=bundle_id,
        metadata=EvidenceUploadMetadata(),
        files=[
            StoredEvidenceFile(
                detail=UploadedEvidenceFile(
                    id=file_id,
                    file_order=0,
                    media_type="image/png",
                    sha256=sha256(PNG).hexdigest(),
                    byte_size_original=len(PNG),
                ),
                original_filename="receipt.png",
                key=evidence_key(
                    access=setup.access,
                    bundle_id=bundle_id,
                    file_id=file_id,
                    variant="original",
                ),
            )
        ],
    )


def test_metadata_and_audit_commit_together(upload_setup: UploadSetup) -> None:
    with Session(upload_setup.engine) as session:
        body = persist(upload_setup, session)
        assert body.status == "uploaded" and not session.in_transaction()
    assert upload_setup.rows() == (1, 1, 1)


def test_recheck_revoked_membership_before_insert(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    with setup.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == setup.access.user_id,
            )
        )
    with Session(setup.engine) as session, pytest.raises(LedgerNotFound):
        persist(setup, session)
    assert setup.rows() == (0, 0, 0)


def test_service_rejects_viewer_before_sql(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    setup.access = setup.access.model_copy(update={"role": "viewer"})
    with Session(setup.engine) as session, pytest.raises(InsufficientLedgerRole):
        persist(setup, session)
    assert setup.rows() == (0, 0, 0)


@pytest.mark.parametrize("ambiguous", [False, True])
def test_definite_and_ambiguous_commit_failures_are_distinct(
    upload_setup: UploadSetup, ambiguous: bool
) -> None:
    def fail_commit(session: Session) -> None:
        if ambiguous:
            raise OperationalError(
                None, None, psycopg.OperationalError(), connection_invalidated=True
            )
        raise IntegrityError(None, None, psycopg.errors.CheckViolation())

    expected = EvidenceCommitUnknown if ambiguous else IntegrityError
    with Session(upload_setup.engine) as session:
        event.listen(session, "before_commit", fail_commit)
        with pytest.raises(expected):
            persist(upload_setup, session)
    assert upload_setup.rows() == (0, 0, 0)


def test_postgres_statement_completion_unknown_is_not_a_definite_rollback(
    upload_setup: UploadSetup,
) -> None:
    def unknown_completion(session: Session) -> None:
        raise OperationalError(None, None, psycopg.errors.StatementCompletionUnknown())

    with Session(upload_setup.engine) as session:
        event.listen(session, "before_commit", unknown_completion)
        with pytest.raises(EvidenceCommitUnknown):
            persist(upload_setup, session)
