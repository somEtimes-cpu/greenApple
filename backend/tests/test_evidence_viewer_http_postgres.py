"""Real JWT/ledger/content boundaries; generated evidence, never private receipts."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select, update
from sqlalchemy.orm import Session
from test_evidence_media_validation import pdf
from test_evidence_schema_postgres import file as seed_file
from test_evidence_upload_http_postgres import PNG, UploadSetup, code, upload_setup

from app.auth.ledger import LedgerAccess
from app.evidence.preprocessing_service import preprocess_evidence_file
from app.models import (
    EvidenceBundle,
    EvidenceFile,
    LedgerMembership,
    TransactionProposal,
)

__all__ = ["upload_setup"]


@pytest.fixture
def viewer_setup(upload_setup: UploadSetup) -> Iterator[UploadSetup]:
    yield upload_setup


def process_upload(
    setup: UploadSetup, receipt: Any, access: LedgerAccess | None = None
) -> None:
    for file in receipt["files"]:
        asyncio.run(
            preprocess_evidence_file(
                engine=setup.engine,
                storage=setup.app.state.evidence_storage,
                access=access or setup.access,
                file_id=UUID(file["id"]),
            )
        )


def get(setup: UploadSetup, suffix: str, *, other: bool = False) -> Any:
    actor = setup.other if other else setup.access
    return setup.client.get(
        f"/api/v1/ledgers/{actor.ledger_id}/evidence/{suffix}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
    )


def test_upload_pending_then_ordered_preview_and_full_content(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"second"])
    assert receipt.status_code == 201
    bundle_id = receipt.json()["id"]
    pending = get(setup, f"bundles/{bundle_id}").json()
    assert [file["state"] for file in pending["files"]] == ["not_processed"] * 2
    process_upload(setup, receipt.json())
    detail = get(setup, f"bundles/{bundle_id}")
    assert detail.status_code == 200
    files = detail.json()["files"]
    assert [file["id"] for file in files] == [f["id"] for f in receipt.json()["files"]]
    assert [file["file_order"] for file in files] == [0, 1]
    assert [file["state"] for file in files] == ["processed", "processed"]
    assert detail.json()["next_file_order"] is None
    page = get(setup, "bundles")
    assert page.json()["next_cursor"] is None
    assert page.json()["items"][0]["first_file"] == files[0]
    assert page.json()["items"][0]["file_count"] == 2
    assert "storage_key" not in detail.text and "sha256" not in detail.text
    assert "original_filename" not in detail.text
    for variant, media_type in (
        ("thumbnail", "image/webp"),
        ("archival", "image/webp"),
    ):
        response = get(setup, f"files/{files[0]['id']}/download?variant={variant}")
        assert response.status_code == 200
        assert response.headers["content-type"] == media_type
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-disposition"] == "inline"
        assert (
            response.headers["content-security-policy"] == "sandbox; default-src 'none'"
        )
        assert response.headers["cross-origin-resource-policy"] == "same-origin"
        assert response.content
    assert (
        detail.headers["cache-control"] == page.headers["cache-control"] == "no-store"
    )
    with Session(setup.engine) as session:
        assert session.scalar(select(EvidenceFile.original_storage_key)) is None


def test_enqueue_failure_retains_upload_and_originals(
    viewer_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = viewer_setup

    def fail(**kwargs: Any) -> None:
        # A separate connection proves enqueue happens after commit.
        with Session(setup.engine) as session:
            assert session.scalar(
                select(EvidenceBundle.id).where(
                    EvidenceBundle.id == kwargs["bundle_id"]
                )
            )
        raise RuntimeError("private-processing-sentinel")

    monkeypatch.setattr("app.evidence.http.request_evidence_processing", fail)
    receipt = setup.post([PNG, PNG + b"second"])
    assert receipt.status_code == 201
    detail = get(setup, f"bundles/{receipt.json()['id']}")
    assert [f["state"] for f in detail.json()["files"]] == ["not_processed"] * 2
    with Session(setup.engine) as session:
        assert all(session.scalars(select(EvidenceFile.original_storage_key)))
    assert len(setup.storage._objects) == 2
    assert "evidence_enqueue_failed" in caplog.text
    assert "private-processing-sentinel" not in caplog.text + detail.text + receipt.text


def test_pdf_is_document_without_image_content(viewer_setup: UploadSetup) -> None:
    setup = viewer_setup
    receipt = setup.post([pdf()])
    detail = get(setup, f"bundles/{receipt.json()['id']}")
    assert detail.json()["files"][0]["state"] == "document"
    file_id = receipt.json()["files"][0]["id"]
    code(get(setup, f"files/{file_id}/download?variant=archival"), 404, "not_found")
    assert setup.rows() == (1, 1, 1)


def test_retirement_failure_stays_not_processed_with_original(
    viewer_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = viewer_setup

    async def fail_delete(**kwargs: Any) -> None:
        raise RuntimeError("synthetic retirement failure")

    monkeypatch.setattr(setup.storage, "delete", fail_delete)
    receipt = setup.post([PNG])
    assert receipt.status_code == 201
    with pytest.raises(RuntimeError):
        process_upload(setup, receipt.json())
    file_id = receipt.json()["files"][0]["id"]
    detail = get(setup, f"bundles/{receipt.json()['id']}").json()
    assert detail["files"][0]["state"] == "not_processed"
    with Session(setup.engine) as session:
        row = session.get(EvidenceFile, UUID(file_id))
        assert row is not None and row.original_storage_key
        assert row.archival_storage_key and row.processing_storage_key
        assert row.original_storage_key in setup.storage._objects
    code(get(setup, f"files/{file_id}/download?variant=thumbnail"), 404, "not_found")


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_role_matrix_foreign_children_and_revocation(
    viewer_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    setup = viewer_setup
    a = setup.post([PNG]).json()
    process_upload(setup, a)
    b = setup.post(
        [PNG + b"other"],
        ledger=setup.other.ledger_id,
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str(setup.other.user_id))
        },
    ).json()
    process_upload(setup, b, setup.other)
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    token = setup.token_for(subject=str(setup.access.user_id))
    headers = {"Authorization": "Bearer " + token}
    base = f"/api/v1/ledgers/{setup.access.ledger_id}/evidence"
    for suffix in (
        "bundles",
        f"bundles/{a['id']}",
        f"files/{a['files'][0]['id']}/download?variant=thumbnail",
    ):
        assert setup.client.get(base + "/" + suffix, headers=headers).status_code == 200
    assert [x["id"] for x in get(setup, "bundles").json()["items"]] == [a["id"]]
    assert [x["id"] for x in get(setup, "bundles", other=True).json()["items"]] == [
        b["id"]
    ]
    assert get(setup, f"bundles/{b['id']}", other=True).status_code == 200
    assert (
        get(
            setup, f"files/{b['files'][0]['id']}/download?variant=archival", other=True
        ).status_code
        == 200
    )
    for suffix in (
        f"bundles/{a['id']}",
        f"files/{a['files'][0]['id']}/download?variant=archival",
    ):
        code(get(setup, suffix, other=True), 404, "not_found")
    if role == "viewer":
        code(setup.post([PNG]), 403, "insufficient_ledger_role")

    async def no_io(**kwargs: Any) -> bytes:
        raise AssertionError("denial must precede storage IO")

    monkeypatch.setattr(setup.storage, "get", no_io)
    for suffix, unknown in (
        (f"bundles/{b['id']}", f"bundles/{uuid4()}"),
        (
            f"files/{b['files'][0]['id']}/download?variant=thumbnail",
            f"files/{uuid4()}/download?variant=thumbnail",
        ),
    ):
        denied = setup.client.get(base + "/" + suffix, headers=headers)
        missing = setup.client.get(base + "/" + unknown, headers=headers)
        code(denied, 404, "not_found")
        assert denied.json() == missing.json()
    foreign_base = f"/api/v1/ledgers/{setup.other.ledger_id}/evidence"
    code(setup.client.get(foreign_base + "/bundles", headers=headers), 404, "not_found")
    code(get(setup, f"bundles?cursor={b['id']}"), 404, "not_found")
    with setup.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id
            )
        )
    for suffix in (
        "bundles",
        f"bundles/{a['id']}",
        f"files/{a['files'][0]['id']}/download?variant=thumbnail",
    ):
        code(setup.client.get(base + "/" + suffix, headers=headers), 404, "not_found")


def test_pagination_is_newest_first_stable_and_batched(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    ids = [setup.post([PNG + str(i).encode()]).json()["id"] for i in range(3)]
    assert [i["id"] for i in get(setup, "bundles").json()["items"]] == ids[::-1]
    # Timestamp ties use descending UUID, independent of insertion order.
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.ledger_id == setup.access.ledger_id)
            .values(created_at="2026-10-18T12:00:00Z")
        )
    statements: list[str] = []

    def observe(*args: Any) -> None:
        if args[2].lstrip().startswith("SELECT"):
            statements.append(args[2])

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        first = get(setup, "bundles?limit=2").json()
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    expected = sorted(ids, reverse=True)
    assert [i["id"] for i in first["items"]] == expected[:2]
    assert first["next_cursor"] == expected[1]
    second = get(setup, f"bundles?limit=2&cursor={first['next_cursor']}").json()
    assert [i["id"] for i in second["items"]] == expected[2:]
    assert second["next_cursor"] is None
    # Dependency membership queries plus fixed metadata queries, never one per bundle.
    assert 3 <= len(statements) <= 6
    for statement in statements:
        if "evidence_" in statement:
            assert "ledger_id" in statement


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=51", "cursor=bad", "unknown=1", "limit=2&limit=3"]
)
def test_invalid_list_inputs_are_sanitized(
    viewer_setup: UploadSetup, query: str
) -> None:
    code(get(viewer_setup, "bundles?" + query), 422, "validation_error")


def test_content_key_tampering_and_storage_failure_are_private(
    viewer_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG, PNG + b"2"]).json()
    process_upload(setup, receipt)
    first, second = [UUID(f["id"]) for f in receipt["files"]]
    with Session(setup.engine) as session, session.begin():
        a, b = session.get(EvidenceFile, first), session.get(EvidenceFile, second)
        assert a is not None and b is not None
        a.thumbnail_storage_key = b.thumbnail_storage_key

    async def no_io(**kwargs: Any) -> bytes:
        raise AssertionError("key mismatch must precede storage IO")

    monkeypatch.setattr(setup.storage, "get", no_io)
    code(get(setup, f"files/{first}/download?variant=thumbnail"), 404, "not_found")
    code(
        get(setup, f"files/{first}/download?variant=original"), 422, "validation_error"
    )
    code(
        get(setup, f"files/{first}/download?variant=thumbnail&key=private-sentinel"),
        422,
        "validation_error",
    )
    code(
        get(setup, f"files/{second}/download?variant=thumbnail"),
        503,
        "evidence_unavailable",
    )


def test_missing_auth_for_all_reads(viewer_setup: UploadSetup) -> None:
    setup = viewer_setup
    base = f"/api/v1/ledgers/{setup.access.ledger_id}/evidence"
    for suffix in (
        "bundles",
        f"bundles/{uuid4()}",
        f"files/{uuid4()}/download?variant=thumbnail",
    ):
        code(setup.client.get(base + "/" + suffix), 401, "authentication_required")


def test_ordered_file_continuation_and_empty_bundle(viewer_setup: UploadSetup) -> None:
    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    bundle_id = UUID(receipt["id"])
    with Session(setup.engine) as session, session.begin():
        # Simulate a future appended bundle: reads must stay bounded already.
        for order in reversed(range(1, 102)):
            seed_file(
                session,
                ledger_id=setup.access.ledger_id,
                bundle_id=bundle_id,
                order=order,
            )
    first = get(setup, f"bundles/{bundle_id}").json()
    assert [f["file_order"] for f in first["files"]] == list(range(100))
    assert first["next_file_order"] == 99
    second = get(setup, f"bundles/{bundle_id}?after_file_order=99").json()
    assert [f["file_order"] for f in second["files"]] == [100, 101]
    assert second["next_file_order"] is None
    for raw in ("-2", "2147483648", "bad", "0&after_file_order=1"):
        code(
            get(setup, f"bundles/{bundle_id}?after_file_order={raw}"),
            422,
            "validation_error",
        )
    with setup.engine.begin() as connection:
        connection.execute(
            delete(EvidenceFile).where(EvidenceFile.evidence_bundle_id == bundle_id)
        )
    result = get(setup, "bundles").json()["items"][0]
    assert result["file_count"] == 0 and result["first_file"] is None
    assert get(setup, f"bundles/{bundle_id}").json()["files"] == []


@pytest.mark.parametrize("failure", ["missing", "unavailable", "oversize", "empty"])
def test_content_failures_do_not_leak_or_cache(
    viewer_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    from app.storage import MAX_OBJECT_BYTES, EvidenceObjectNotFound

    setup = viewer_setup
    receipt = setup.post([PNG]).json()
    process_upload(setup, receipt)
    file_id = receipt["files"][0]["id"]

    async def fail(**kwargs: Any) -> bytes:
        if failure == "missing":
            raise EvidenceObjectNotFound("private-sentinel")
        if failure == "oversize":
            return b"x" * (MAX_OBJECT_BYTES + 1)
        if failure == "empty":
            return b""
        raise RuntimeError("private-sentinel")

    monkeypatch.setattr(setup.storage, "get", fail)
    response = get(setup, f"files/{file_id}/download?variant=thumbnail")
    code(
        response,
        404 if failure == "missing" else 503,
        "not_found" if failure == "missing" else "evidence_unavailable",
    )
    assert "private-sentinel" not in response.text


def test_list_proposal_metadata_is_page_batched_and_ledger_scoped(
    viewer_setup: UploadSetup,
) -> None:
    setup = viewer_setup
    ids = [UUID(setup.post([PNG + str(i).encode()]).json()["id"]) for i in range(4)]
    pending_id = uuid4()
    with Session(setup.engine) as session, session.begin():
        for bundle_id, status in zip(ids, ("pending", "rejected", "accepted")):
            session.add(
                TransactionProposal(
                    id=pending_id if status == "pending" else uuid4(),
                    ledger_id=setup.access.ledger_id,
                    evidence_bundle_id=bundle_id,
                    origin="evidence",
                    status=status,
                    normalized_candidate={},
                    accepted_at=datetime.now(UTC) if status == "accepted" else None,
                    rejected_at=datetime.now(UTC) if status == "rejected" else None,
                )
            )
        session.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id.in_(ids[:2]))
            .values(status="review_required")
        )
        session.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == ids[2])
            .values(status="saved")
        )
    statements: list[tuple[str, Any]] = []

    def observe(*args: Any) -> None:
        if args[2].lstrip().startswith("SELECT") and "transaction_proposals" in args[2]:
            statements.append((args[2], args[3]))

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        page = get(setup, "bundles?limit=4").json()
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    rows = {UUID(row["id"]): row for row in page["items"]}
    assert [rows[id]["status"] for id in ids] == [
        "review_required",
        "review_required",
        "saved",
        "uploaded",
    ]
    assert [rows[id]["pending_proposal_id"] for id in ids] == [
        str(pending_id),
        None,
        None,
        None,
    ]
    assert len(statements) == 1
    sql, parameters = statements[0]
    assert "transaction_proposals.evidence_bundle_id IN (" in sql
    assert "transaction_proposals.ledger_id =" in sql
    assert "transaction_proposals.status =" in sql
    assert set(ids).issubset(set(parameters.values()))
    assert (
        setup.access.ledger_id in parameters.values()
        and "pending" in parameters.values()
    )
    assert get(setup, "bundles", other=True).json()["items"] == []
