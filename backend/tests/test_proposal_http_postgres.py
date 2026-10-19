"""Real JWT membership and explicit private proposal response projection."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup

from app.models import LedgerMembership
from app.models import TransactionProposal as P

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


def read(
    case: ExtractionSetup,
    proposal_id: UUID,
    *,
    actor: Any = None,
    ledger: UUID | None = None,
) -> Any:
    setup = case.upload
    actor = actor or setup.access
    return setup.client.get(
        f"/api/v1/ledgers/{ledger or actor.ledger_id}/proposals/{proposal_id}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
    )


def published(case: ExtractionSetup) -> UUID:
    case.run()
    with Session(case.upload.engine) as session:
        row = session.scalar(select(P).where(P.evidence_bundle_id == case.bundle_id))
        assert row
        return row.id


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_owner_and_members_read_only_validated_candidate(
    extraction_setup: ExtractionSetup,
    role: str,
) -> None:
    case = extraction_setup
    proposal_id = published(case)
    actor = case.upload.access
    with case.upload.engine.begin() as connection:
        connection.execute(
            update(P)
            .where(P.id == proposal_id)
            .values(
                raw_model_output={"private_raw": "PRIVATE RAW SENTINEL"},
                raw_user_input="PRIVATE USER SENTINEL",
            )
        )
        if role != "owner":
            actor = case.upload.other
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=case.upload.access.ledger_id,
                    user_id=actor.user_id,
                    role=role,
                )
            )
    response = read(case, proposal_id, actor=actor, ledger=case.upload.access.ledger_id)
    assert (
        response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    )
    body = response.json()
    assert set(body) == {
        "id",
        "evidence_bundle_id",
        "origin",
        "status",
        "requires_review",
        "overall_confidence",
        "created_at",
        "candidate",
    }
    assert body["candidate"]["transaction"]["amount"] == "54.7525"
    assert body["requires_review"] is True and body["status"] == "pending"
    assert all(
        text not in response.text
        for text in (
            "raw_model_output",
            "raw_user_input",
            "PRIVATE",
            "document_extraction_id",
        )
    )


def test_foreign_ledger_nonmember_and_missing_are_identical(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    proposal_id = published(case)
    responses = [
        read(case, uuid4()),
        read(
            case,
            proposal_id,
            actor=case.upload.other,
            ledger=case.upload.access.ledger_id,
        ),
        read(case, proposal_id, actor=case.upload.other),
        read(case, proposal_id, ledger=case.upload.other.ledger_id),
    ]
    for response in responses:
        assert response.status_code == 404
        assert response.json() == {
            "error": {"code": "not_found", "message": "Not found.", "details": {}}
        }
        assert response.headers["Cache-Control"] == "no-store"
    unauthenticated = case.upload.client.get(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/proposals/{proposal_id}"
    )
    assert unauthenticated.status_code == 401


def test_invalid_stored_candidate_fails_closed_without_text(
    extraction_setup: ExtractionSetup,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = extraction_setup
    proposal_id = published(case)
    with case.upload.engine.begin() as connection:
        connection.execute(
            update(P)
            .where(P.id == proposal_id)
            .values(normalized_candidate={"private": "SECRET STORED CANDIDATE"})
        )
    response = read(case, proposal_id)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.headers["Cache-Control"] == "no-store"
    assert "SECRET" not in response.text + caplog.text
