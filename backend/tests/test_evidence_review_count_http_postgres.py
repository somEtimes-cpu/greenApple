"""Pending evidence counts use real membership, exact statuses and one indexed read."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import event, insert, text
from sqlalchemy.orm import Session
from test_evidence_schema_postgres import bundle
from test_evidence_upload_http_postgres import UploadSetup, upload_setup

from app.evidence.reads import EvidenceReviewCount, get_evidence_review_count_for_ledger
from app.models import LedgerMembership, TransactionProposal

__all__ = ["upload_setup"]


def seed(setup: UploadSetup) -> None:
    with Session(setup.engine) as session, session.begin():
        for access, statuses in (
            (
                setup.access,
                ["pending", "pending", "accepted", "rejected", "superseded", None],
            ),
            (setup.other, ["pending"]),
        ):
            for status in statuses:
                bundle_id = bundle(
                    session, user_id=access.user_id, ledger_id=access.ledger_id
                )
                if status:
                    session.add(
                        TransactionProposal(
                            ledger_id=access.ledger_id,
                            evidence_bundle_id=bundle_id,
                            origin="evidence",
                            status=status,
                            normalized_candidate={},
                            accepted_at=datetime.now(UTC)
                            if status == "accepted"
                            else None,
                            rejected_at=datetime.now(UTC)
                            if status == "rejected"
                            else None,
                        )
                    )
        session.add(
            TransactionProposal(
                ledger_id=setup.access.ledger_id,
                evidence_bundle_id=None,
                origin="natural_language",
                status="pending",
                normalized_candidate={},
            )
        )


def read(
    setup: UploadSetup, *, user: UUID | None = None, ledger: UUID | None = None
) -> Any:
    return setup.client.get(
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}/evidence/review-count",
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(user or setup.access.user_id))
        },
    )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_review_count_members_allowed_and_exact(
    upload_setup: UploadSetup, role: str
) -> None:
    setup = upload_setup
    seed(setup)
    user = setup.access.user_id
    if role != "owner":
        user = setup.other.user_id
        with setup.engine.begin() as connection:
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=user,
                    role=role,
                )
            )
    response = read(setup, user=user)
    assert response.status_code == 200
    assert response.json() == {"count": 2}
    assert response.headers["cache-control"] == "no-store"


def test_review_count_empty_and_other_ledger(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    assert read(setup).json() == {"count": 0}
    seed(setup)
    assert read(
        setup, user=setup.other.user_id, ledger=setup.other.ledger_id
    ).json() == {"count": 1}


def test_review_count_foreign_and_missing_ledgers_are_neutral(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    seed(setup)
    foreign = read(setup, user=setup.other.user_id)
    missing = read(setup, user=setup.other.user_id, ledger=uuid4())
    assert foreign.status_code == missing.status_code == 404
    assert (
        foreign.json()
        == missing.json()
        == {"error": {"code": "not_found", "message": "Not found.", "details": {}}}
    )
    assert (
        foreign.headers["cache-control"]
        == missing.headers["cache-control"]
        == "no-store"
    )


def test_review_count_requires_authentication_and_rejects_query(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    path = f"/api/v1/ledgers/{setup.access.ledger_id}/evidence/review-count"
    assert setup.client.get(path).status_code == 401
    assert (
        setup.client.get(
            path + "?ledger_id=" + str(setup.other.ledger_id),
            headers={
                "Authorization": "Bearer "
                + setup.token_for(subject=str(setup.access.user_id))
            },
        ).status_code
        == 422
    )


def test_review_count_is_one_count_query_supported_by_pending_index(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    seed(setup)
    # A mostly completed history makes the tiny pending partial index useful.
    with setup.engine.begin() as connection:
        connection.execute(
            insert(TransactionProposal),
            [
                {
                    "id": uuid4(),
                    "ledger_id": setup.access.ledger_id,
                    "origin": "natural_language",
                    "status": "accepted",
                    "accepted_at": datetime.now(UTC),
                    "normalized_candidate": {},
                }
                for _ in range(500)
            ],
        )
    statements: list[tuple[str, Any]] = []

    def capture(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        statements.append((statement, parameters))

    event.listen(setup.engine, "before_cursor_execute", capture)
    try:
        with Session(setup.engine) as session:
            assert (
                get_evidence_review_count_for_ledger(
                    session=session, access=setup.access
                ).count
                == 2
            )
    finally:
        event.remove(setup.engine, "before_cursor_execute", capture)
    assert len(statements) == 1
    sql, params = statements[0]
    assert "count(*)" in sql and "transaction_proposals.ledger_id =" in sql
    assert "evidence_bundle_id IS NOT NULL" in sql
    with setup.engine.begin() as connection:
        connection.execute(text("ANALYZE transaction_proposals"))
        plan = connection.exec_driver_sql("EXPLAIN " + sql, params).scalars().all()
    assert "uq_transaction_proposals_pending_bundle" in "\n".join(plan)


@pytest.mark.parametrize(
    "payload",
    [{"count": "2"}, {"count": True}, {"count": 1.2}, {"count": 2, "extra": 1}],
)
def test_review_count_contract_rejects_nonintegers_and_extra_fields(
    payload: Any,
) -> None:
    with pytest.raises(ValidationError):
        EvidenceReviewCount.model_validate(payload)
