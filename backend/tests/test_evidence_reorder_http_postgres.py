"""Reorder against real JWT/membership/PostgreSQL constraints; synthetic files."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import PNG, UploadSetup, code
from test_evidence_viewer_http_postgres import get, upload_setup, viewer_setup

from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
from app.evidence_contracts import EvidenceReorder
from app.evidence_reorder import reorder_evidence_files_for_ledger
from app.models import (
    AuditEvent,
    EvidenceBundle,
    EvidenceBundleStatus,
    EvidenceFile,
    LedgerMembership,
)

__all__ = ["upload_setup", "viewer_setup"]


def reorder(
    setup: UploadSetup, bundle_id: str, ids: list[str], *, other: bool = False
) -> Any:
    actor = setup.other if other else setup.access
    return setup.client.put(
        f"/api/v1/ledgers/{actor.ledger_id}/evidence/bundles/{bundle_id}/order",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        json={"file_ids": ids},
    )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_reverse_three_after_inline_preprocessing_persists_and_audits(
    viewer_setup: UploadSetup, role: str
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"2", PNG + b"3"]).json()
    before = get(setup, f"bundles/{receipt['id']}").json()
    assert before["status"] == "uploaded"
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    ids = [f["id"] for f in receipt["files"]][::-1]
    statements: list[str] = []

    def observe(*args: Any) -> None:
        statements.append(args[2])

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = reorder(setup, receipt["id"], ids)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert set(result) == set(before)
    assert [f["id"] for f in result["files"]] == ids
    assert [f["file_order"] for f in result["files"]] == [0, 1, 2]
    assert all(f["state"] == "processed" for f in result["files"])
    assert get(setup, f"bundles/{receipt['id']}").json() == result
    assert any("evidence_bundles" in s and "FOR UPDATE" in s for s in statements)
    for statement in statements:
        if "evidence_" in statement and statement.startswith(("SELECT", "UPDATE")):
            assert "ledger_id" in statement
    with Session(setup.engine) as session:
        audit = session.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "evidence.reordered")
        ).one()
        assert audit.resource_id == UUID(receipt["id"])
        assert audit.ledger_id == setup.access.ledger_id
        assert audit.user_id == setup.access.user_id and audit.metadata_json is None


@pytest.mark.parametrize(
    "invalid",
    ["duplicate", "missing", "foreign_bundle", "foreign_ledger", "unknown", "empty"],
)
def test_non_permutations_leave_everything_unchanged(
    viewer_setup: UploadSetup, invalid: str
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"2", PNG + b"3"]).json()
    ids = [f["id"] for f in receipt["files"]]
    before = get(setup, f"bundles/{receipt['id']}").json()
    if invalid == "duplicate":
        ids[-1] = ids[0]
    elif invalid == "missing":
        ids.pop()
    elif invalid == "empty":
        ids = []
    elif invalid == "unknown":
        ids[-1] = str(uuid4())
    else:
        kwargs = (
            {}
            if invalid == "foreign_bundle"
            else {
                "ledger": setup.other.ledger_id,
                "headers": {
                    "Authorization": "Bearer "
                    + setup.token_for(subject=str(setup.other.user_id))
                },
            }
        )
        ids[-1] = setup.post([PNG], **kwargs).json()["files"][0]["id"]
    counts = setup.rows()
    code(reorder(setup, receipt["id"], ids), 422, "validation_error")
    assert get(setup, f"bundles/{receipt['id']}").json() == before
    assert setup.rows() == counts


@pytest.mark.parametrize("status", list(EvidenceBundleStatus))
def test_status_gate_and_single_file_noop(
    viewer_setup: UploadSetup, status: EvidenceBundleStatus
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    ids = [receipt["files"][0]["id"]]
    with setup.engine.begin() as conn:
        conn.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == UUID(receipt["id"]))
            .values(status=status)
        )
    before = get(setup, f"bundles/{receipt['id']}").json()
    response = reorder(setup, receipt["id"], ids)
    if status in {"uploaded", "queued", "preprocessing"}:
        assert response.status_code == 200, response.text
        assert response.json() == before
    else:
        code(response, 409, "evidence_bundle_not_reorderable")
    assert get(setup, f"bundles/{receipt['id']}").json() == before


def test_foreign_bundles_viewer_missing_auth_and_revocation(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    ids = [receipt["files"][0]["id"]]
    denied = reorder(setup, receipt["id"], ids, other=True)
    code(denied, 404, "not_found")
    assert denied.json() == reorder(setup, str(uuid4()), ids, other=True).json()
    own_missing = reorder(setup, str(uuid4()), ids)
    code(own_missing, 404, "not_found")
    assert own_missing.json() == denied.json()
    other_receipt = setup.post(
        [PNG, PNG + b"other"],
        ledger=setup.other.ledger_id,
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.other.user_id))
        },
    ).json()
    other_ids = [f["id"] for f in other_receipt["files"]][::-1]
    allowed = reorder(setup, other_receipt["id"], other_ids, other=True)
    assert allowed.status_code == 200
    assert [f["id"] for f in allowed.json()["files"]] == other_ids
    code(reorder(setup, other_receipt["id"], other_ids), 404, "not_found")
    path = (
        f"/api/v1/ledgers/{setup.access.ledger_id}/evidence"
        f"/bundles/{receipt['id']}/order"
    )
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.access.user_id))
    }
    code(setup.client.put(path, json={"file_ids": ids}), 401, "authentication_required")
    other = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.other.user_id))
    }
    code(setup.client.put(path, headers=other, content=b"invalid"), 404, "not_found")
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="viewer")
        )
    code(
        setup.client.put(path, headers=headers, content=b"invalid"),
        403,
        "insufficient_ledger_role",
    )
    with setup.engine.begin() as conn:
        conn.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id
            )
        )
    code(
        setup.client.put(path, headers=headers, json={"file_ids": ids}),
        404,
        "not_found",
    )


def test_failure_after_updates_rolls_back_order_and_audit(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"2", PNG + b"3"]).json()
    before = get(setup, f"bundles/{receipt['id']}").json()
    counts = setup.rows()

    def reject_audit(*args: Any) -> None:
        if args[2].startswith("INSERT INTO audit_events"):
            raise RuntimeError("private-reorder-sentinel")

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", reject_audit)
    try:
        response = reorder(
            setup, receipt["id"], [f["id"] for f in receipt["files"]][::-1]
        )
    finally:
        event.remove(engine, "before_cursor_execute", reject_audit)
    assert response.status_code >= 500
    assert "private-reorder-sentinel" not in response.text
    assert get(setup, f"bundles/{receipt['id']}").json() == before
    assert setup.rows() == counts


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        b"{}",
        b'{"file_ids":["bad"]}',
        b'{"file_ids":[],"ledger_id":"private-sentinel"}',
        b"[]",
    ],
)
def test_malformed_contract_is_private(
    viewer_setup: UploadSetup, payload: bytes
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    path = (
        f"/api/v1/ledgers/{setup.access.ledger_id}/evidence"
        f"/bundles/{receipt['id']}/order"
    )
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.access.user_id)),
        "Content-Type": "application/json",
    }
    response = setup.client.put(path, headers=headers, content=payload)
    code(response, 422, "validation_error")
    assert "private-sentinel" not in response.text
    code(
        setup.client.put(path, headers=headers, content=b" " * 65537),
        413,
        "request_body_too_large",
    )


def test_sparse_orders_normalize_without_constraint_collision(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"2", PNG + b"3"]).json()
    with setup.engine.begin() as conn:
        conn.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id == UUID(receipt["files"][-1]["id"]))
            .values(file_order=50)
        )
    response = reorder(setup, receipt["id"], [f["id"] for f in receipt["files"]][::-1])
    assert response.status_code == 200, response.text
    assert [f["file_order"] for f in response.json()["files"]] == [0, 1, 2]


@pytest.mark.parametrize("role", ["viewer", None])
def test_service_rechecks_stale_authorized_context(
    viewer_setup: UploadSetup, role: str | None
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    with setup.engine.begin() as conn:
        query = LedgerMembership.ledger_id == setup.access.ledger_id
        if role is None:
            conn.execute(delete(LedgerMembership).where(query))
        else:
            conn.execute(update(LedgerMembership).where(query).values(role=role))
    counts = setup.rows()
    expected = LedgerNotFound if role is None else InsufficientLedgerRole
    with Session(setup.engine) as session, pytest.raises(expected):
        reorder_evidence_files_for_ledger(
            session=session,
            access=setup.access,
            bundle_id=UUID(receipt["id"]),
            data=EvidenceReorder(file_ids=[UUID(receipt["files"][0]["id"])]),
        )
    assert setup.rows() == counts


def test_temporary_integer_overflow_rejected_before_mutation(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    with setup.engine.begin() as conn:
        conn.execute(
            update(EvidenceFile)
            .where(EvidenceFile.id == UUID(receipt["files"][0]["id"]))
            .values(file_order=2147483647)
        )
    counts = setup.rows()
    code(
        reorder(setup, receipt["id"], [receipt["files"][0]["id"]]),
        422,
        "validation_error",
    )
    assert (
        get(setup, f"bundles/{receipt['id']}").json()["files"][0]["file_order"]
        == 2147483647
    )
    assert setup.rows() == counts
