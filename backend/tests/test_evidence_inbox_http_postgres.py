"""Inbox groups agree with scoped counts and retain bounded stable pagination."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, insert, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import UploadSetup, code, upload_setup

from app.evidence.reads import get_evidence_inbox_counts_for_ledger
from app.models import (
    EvidenceBundle,
    EvidenceBundleStatus,
    LedgerMembership,
    TransactionProposal,
)

__all__ = ["upload_setup"]


def seed(setup: UploadSetup) -> dict[str, list[str]]:
    expected: dict[str, list[str]] = {
        state: [] for state in ("all", "processing", "review", "failed", "saved")
    }
    with Session(setup.engine) as session, session.begin():
        for group, status, proposal_status in (
            ("all", "uploaded", "pending"),
            ("all", "ready", None),
            ("all", "review_required", None),
            ("all", "review_required", "accepted"),
            ("all", "review_required", "rejected"),
            ("all", "review_required", "superseded"),
            ("processing", "queued", None),
            ("processing", "preprocessing", None),
            ("processing", "extracting", None),
            ("processing", "interpreting", None),
            ("review", "review_required", "pending"),
            ("failed", "failed", None),
            ("saved", "saved", None),
        ):
            bundle_id = uuid4()
            session.add(
                EvidenceBundle(
                    id=bundle_id,
                    ledger_id=setup.access.ledger_id,
                    created_by_user_id=setup.access.user_id,
                    source_type="receipt_photo",
                    status=EvidenceBundleStatus(status),
                    created_at=datetime(2026, 10, 31, tzinfo=UTC),
                )
            )
            expected["all"].append(str(bundle_id))
            if group != "all":
                expected[group].append(str(bundle_id))
            if proposal_status:
                session.flush()
                session.add(
                    TransactionProposal(
                        ledger_id=setup.access.ledger_id,
                        evidence_bundle_id=bundle_id,
                        origin="evidence",
                        status=proposal_status,
                        normalized_candidate={},
                        accepted_at=datetime.now(UTC)
                        if proposal_status == "accepted"
                        else None,
                        rejected_at=datetime.now(UTC)
                        if proposal_status == "rejected"
                        else None,
                    )
                )
        session.add(
            EvidenceBundle(
                ledger_id=setup.other.ledger_id,
                created_by_user_id=setup.other.user_id,
                source_type="receipt_photo",
                status=EvidenceBundleStatus.FAILED,
            )
        )
        session.add(
            TransactionProposal(
                ledger_id=setup.access.ledger_id,
                origin="natural_language",
                status="pending",
                normalized_candidate={},
            )
        )
    return {key: sorted(ids, reverse=True) for key, ids in expected.items()}


def read(
    setup: UploadSetup,
    suffix: str,
    *,
    user: UUID | None = None,
    ledger: UUID | None = None,
) -> Any:
    return setup.client.get(
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}/evidence/{suffix}",
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(user or setup.access.user_id))
        },
    )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_inbox_role_matrix_groups_counts_and_no_cache(
    upload_setup: UploadSetup, role: str
) -> None:
    setup = upload_setup
    expected = seed(setup)
    user = setup.access.user_id
    if role != "owner":
        user = setup.other.user_id
        with setup.engine.begin() as connection:
            connection.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id, user_id=user, role=role
                )
            )
    for state, ids in expected.items():
        suffix = "bundles" if state == "all" else f"bundles?state={state}"
        response = read(setup, suffix, user=user)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        page = response.json()
        assert [item["id"] for item in page["items"]] == ids
        assert page["next_cursor"] is None
        if state == "review":
            assert all(item["pending_proposal_id"] for item in page["items"])
    counts = read(setup, "bundles/counts", user=user)
    assert counts.status_code == 200
    assert counts.headers["cache-control"] == "no-store"
    assert counts.json() == {state: len(ids) for state, ids in expected.items()}
    # Existing clients retain the original count and its pending-only meaning.
    assert read(setup, "review-count", user=user).json() == {"count": 2}


def test_inbox_empty_and_other_ledger(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    assert read(setup, "bundles/counts").json() == {
        "all": 0,
        "processing": 0,
        "review": 0,
        "failed": 0,
        "saved": 0,
    }
    for state in ("processing", "review", "failed", "saved"):
        assert read(setup, f"bundles?state={state}").json() == {
            "items": [],
            "next_cursor": None,
        }
    seed(setup)
    counts = read(
        setup, "bundles/counts", user=setup.other.user_id, ledger=setup.other.ledger_id
    )
    assert counts.json() == {
        "all": 1,
        "processing": 0,
        "review": 0,
        "failed": 1,
        "saved": 0,
    }
    page = read(
        setup,
        "bundles?state=failed",
        user=setup.other.user_id,
        ledger=setup.other.ledger_id,
    ).json()
    assert len(page["items"]) == 1


def test_inbox_foreign_missing_and_revoked_membership(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    seed(setup)
    for suffix in ("bundles/counts", "bundles?state=review"):
        for user, ledger in (
            (setup.access.user_id, setup.other.ledger_id),
            (setup.other.user_id, setup.access.ledger_id),
        ):
            foreign = read(setup, suffix, user=user, ledger=ledger)
            missing = read(setup, suffix, user=user, ledger=uuid4())
            code(foreign, 404, "not_found")
            code(missing, 404, "not_found")
            assert foreign.json() == missing.json()
    foreign_id = read(
        setup,
        "bundles?state=failed",
        user=setup.other.user_id,
        ledger=setup.other.ledger_id,
    ).json()["items"][0]["id"]
    code(read(setup, f"bundles?state=failed&cursor={foreign_id}"), 404, "not_found")
    code(read(setup, f"bundles?state=failed&cursor={uuid4()}"), 404, "not_found")
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.access.user_id))
    }
    base = f"/api/v1/ledgers/{setup.access.ledger_id}/evidence/"
    for suffix in ("bundles/counts", "bundles?state=review"):
        assert setup.client.get(base + suffix, headers=headers).status_code == 200
    with setup.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == setup.access.user_id,
            )
        )
    for suffix in ("bundles/counts", "bundles?state=review"):
        code(setup.client.get(base + suffix, headers=headers), 404, "not_found")


def test_inbox_filtered_cursor_pagination(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    expected = seed(setup)["processing"]
    first = read(setup, "bundles?state=processing&limit=2").json()
    assert [item["id"] for item in first["items"]] == expected[:2]
    assert first["next_cursor"] == expected[1]
    # Retrying a page changes its state before the next page is fetched.
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(
                EvidenceBundle.ledger_id == setup.access.ledger_id,
                EvidenceBundle.id == UUID(first["next_cursor"]),
            )
            .values(status=EvidenceBundleStatus.SAVED)
        )
    second = read(
        setup, f"bundles?state=processing&limit=2&cursor={first['next_cursor']}"
    ).json()
    assert [item["id"] for item in second["items"]] == expected[2:]
    assert second["next_cursor"] is None


@pytest.mark.parametrize(
    "suffix",
    [
        "bundles?state=all",
        "bundles?state=ready",
        "bundles?state=",
        "bundles?state=REVIEW",
        "bundles?state=failed&state=saved",
        "bundles?state=review&unexpected=1",
        "bundles/counts?state=failed",
        "bundles/counts?ledger_id=other",
    ],
)
def test_inbox_rejects_invalid_queries(upload_setup: UploadSetup, suffix: str) -> None:
    code(read(upload_setup, suffix), 422, "validation_error")


def test_inbox_requires_authentication(upload_setup: UploadSetup) -> None:
    base = f"/api/v1/ledgers/{upload_setup.access.ledger_id}/evidence/"
    for suffix in ("bundles/counts", "bundles?state=review"):
        code(upload_setup.client.get(base + suffix), 401, "authentication_required")


def test_inbox_counts_are_one_ledger_scoped_aggregate(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    expected = seed(setup)
    statements: list[tuple[str, Any]] = []

    def capture(*args: Any) -> None:
        statements.append((args[2], args[3]))

    event.listen(setup.engine, "before_cursor_execute", capture)
    try:
        with Session(setup.engine) as session:
            counts = get_evidence_inbox_counts_for_ledger(
                session=session, access=setup.access
            )
        assert counts.model_dump() == {
            state: len(ids) for state, ids in expected.items()
        }
    finally:
        event.remove(setup.engine, "before_cursor_execute", capture)
    assert len(statements) == 1
    sql, params = statements[0]
    assert sql.count("count(*)") == 5
    assert "evidence_bundles.ledger_id =" in sql
    assert "transaction_proposals.ledger_id =" in sql
    assert "transaction_proposals.evidence_bundle_id = evidence_bundles.id" in sql
    assert "EXISTS (SELECT" in sql
    assert setup.access.ledger_id in params.values()
