"""Upload acceptance using real JWT/membership/DB and synthetic evidence only."""

import asyncio
import struct
import zlib
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, event, select, update
from sqlalchemy.orm import Session
from starlette.types import Message
from test_categories_postgres import owner

from app.auth.ledger import LedgerAccess
from app.evidence import http as evidence_http
from app.evidence.contracts import EvidenceUploadLimits
from app.models import (
    AuditEvent,
    Category,
    CorrectionEvent,
    DecisionShadowResult,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceDeletion,
    EvidenceFile,
    Ledger,
    LedgerMembership,
    Merchant,
    MerchantItemMapping,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionItem,
    TransactionItemSource,
    TransactionProposal,
    User,
    UserCategoryPreference,
)
from app.storage import EvidenceStorageUnavailable
from app.storage.memory import MemoryEvidenceStorage


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    + png_chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff"))
    + png_chunk(b"IEND", b"")
)


@dataclass
class UploadSetup:
    client: TestClient
    engine: Engine
    storage: MemoryEvidenceStorage
    access: LedgerAccess
    other: LedgerAccess
    token_for: Callable[..., str]

    @property
    def app(self) -> FastAPI:
        return cast(FastAPI, self.client.app)

    def post(self, files: list[bytes], **kwargs: Any) -> Any:
        headers = kwargs.pop(
            "headers",
            {
                "Authorization": "Bearer "
                + self.token_for(subject=str(self.access.user_id))
            },
        )
        ledger = kwargs.pop("ledger", self.access.ledger_id)
        return self.client.post(
            f"/api/v1/ledgers/{ledger}/evidence/bundles",
            files=[
                ("files", (f"file-{i}.jpg", data, "text/html"))
                for i, data in enumerate(files)
            ],
            headers=headers,
            **kwargs,
        )

    def rows(self) -> tuple[int, int, int]:
        with Session(self.engine) as session:
            counts = [
                len(list(session.scalars(select(model.id))))
                for model in (EvidenceBundle, EvidenceFile, AuditEvent)
            ]
            return counts[0], counts[1], counts[2]


@pytest.fixture
def upload_setup(
    postgres_engine: Engine,
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    token_for: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[UploadSetup]:
    def defer_preprocessing(**kwargs: Any) -> None:
        # Keep upload/stage failure-injection tests at their own boundary.
        pass

    monkeypatch.setattr(
        evidence_http, "request_evidence_processing", defer_preprocessing
    )
    with Session(postgres_engine) as session, session.begin():
        a, ledger = owner(session)
        b, other = owner(session)
    try:
        with tenant_client() as client:
            storage = MemoryEvidenceStorage()
            cast(FastAPI, client.app).state.evidence_storage = storage
            yield UploadSetup(
                client,
                postgres_engine,
                storage,
                LedgerAccess(user_id=a, ledger_id=ledger, role="owner"),
                LedgerAccess(user_id=b, ledger_id=other, role="owner"),
                token_for,
            )
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(
                delete(TransactionItemSource).where(
                    TransactionItemSource.transaction_item_id.in_(
                        select(TransactionItem.id).where(
                            TransactionItem.ledger_id.in_((ledger, other))
                        )
                    )
                )
            )
            for model in (
                TransactionItem,
                CorrectionEvent,
                TransactionEvidence,
                TransactionAllocation,
                Transaction,
                MerchantItemMapping,
                UserCategoryPreference,
                Merchant,
                Category,
                PaymentMethod,
                DecisionShadowResult,
                TransactionProposal,
                DocumentExtractionRecord,
                EvidenceFile,
                EvidenceBundle,
                EvidenceDeletion,
                AuditEvent,
                LedgerMembership,
            ):
                connection.execute(
                    delete(model).where(model.ledger_id.in_((ledger, other)))
                )
            connection.execute(delete(Ledger).where(Ledger.id.in_((ledger, other))))
            connection.execute(delete(User).where(User.id.in_((a, b))))


def code(response: Any, status: int, expected: str) -> None:
    assert response.status_code == status, response.text
    assert response.json() == {
        "error": {
            "code": expected,
            "message": response.json()["error"]["message"],
            "details": {},
        }
    }
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_upload_order_hash_originals_and_audit(
    upload_setup: UploadSetup, role: str
) -> None:
    setup = upload_setup
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    payloads = [PNG, PNG + b"synthetic-second"]
    response = setup.post(
        payloads, data={"source_type": "receipt_photo", "title": "Receipt"}
    )
    assert response.status_code == 201, response.text
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["status"] == "uploaded"
    with Session(setup.engine) as session:
        parent = session.get(EvidenceBundle, UUID(body["id"]))
        assert parent is not None and parent.created_by_user_id == setup.access.user_id
        assert parent.source_type == "receipt_photo" and parent.title == "Receipt"
        rows = list(
            session.scalars(
                select(EvidenceFile)
                .where(EvidenceFile.evidence_bundle_id == parent.id)
                .order_by(EvidenceFile.file_order)
            )
        )
        assert [row.file_order for row in rows] == [0, 1]
        for row, data in zip(rows, payloads, strict=True):
            assert row.sha256 == sha256(data).hexdigest()
            assert row.media_type == "image/png" and row.byte_size_original == len(data)
            assert row.original_storage_key == (
                f"ledgers/{setup.access.ledger_id}/evidence/{parent.id}/original/{row.id}"
            )
            assert (
                asyncio.run(
                    setup.storage.get(access=setup.access, key=row.original_storage_key)
                )
                == data
            )
        audit = session.scalars(
            select(AuditEvent).where(AuditEvent.resource_id == parent.id)
        ).one()
        assert audit.event_type == "evidence.uploaded" and audit.metadata_json is None
    assert setup.rows() == (1, 2, 1)
    assert "storage_key" not in response.text and "file-0.jpg" not in response.text


def test_authorization_precedes_body_and_existence(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.other.user_id))
    }
    first = setup.post([b"bad"], headers=headers)
    code(first, 404, "not_found")
    for ledger in (uuid4(), "invalid"):
        response = setup.post([b"bad"], headers=headers, ledger=ledger)
        assert response.json() == first.json()
        assert response.status_code == 404
    code(setup.post([PNG], headers={}), 401, "authentication_required")
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="viewer")
        )
    code(setup.post([b"bad"]), 403, "insufficient_ledger_role")
    assert setup.rows() == (0, 0, 0) and setup.storage._objects == {}


@pytest.mark.parametrize(
    "data", [b"<html>spoofed jpg</html>", b"MZexecutable", b"PK\x03\x04archive"]
)
def test_spoofed_media_rejected(upload_setup: UploadSetup, data: bytes) -> None:
    code(upload_setup.post([data]), 415, "unsupported_evidence_type")
    assert upload_setup.rows() == (0, 0, 0)


def test_duplicate_digest_rejects_entire_bundle(upload_setup: UploadSetup) -> None:
    code(upload_setup.post([PNG, PNG]), 409, "duplicate_evidence_file")
    assert upload_setup.rows() == (0, 0, 0) and upload_setup.storage._objects == {}


@pytest.mark.parametrize("write_then_fail", [False, True])
def test_mid_bundle_storage_failure_cleans_every_attempt(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, write_then_fail: bool
) -> None:
    setup = upload_setup
    original = setup.storage.put_private
    calls = 0

    async def failing(**kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2 and not write_then_fail:
            raise EvidenceStorageUnavailable
        await original(**kwargs)
        if calls == 2:
            raise EvidenceStorageUnavailable

    monkeypatch.setattr(setup.storage, "put_private", failing)
    code(setup.post([PNG, PNG + b"2"]), 503, "evidence_upload_unavailable")
    assert calls == 2 and setup.rows() == (0, 0, 0) and setup.storage._objects == {}


def test_database_insert_failure_cleans_storage(
    upload_setup: UploadSetup, caplog: pytest.LogCaptureFixture
) -> None:
    setup = upload_setup
    engine = setup.app.state.provisioning_engine

    def reject_audit(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO audit_events"):
            raise RuntimeError("private sentinel SQL must not escape")

    event.listen(engine, "before_cursor_execute", reject_audit)
    try:
        response = setup.post([PNG])
    finally:
        event.remove(engine, "before_cursor_execute", reject_audit)
    code(response, 503, "evidence_upload_unavailable")
    assert "sentinel" not in response.text
    # Operators see the failure's type, never its private message.
    assert '"event":"evidence_upload_failed","error":"RuntimeError"' in caplog.text
    assert "sentinel" not in caplog.text
    assert setup.rows() == (0, 0, 0) and setup.storage._objects == {}


@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("limit", ["file", "bundle", "count"])
def test_upload_limit_boundary_and_boundary_plus_one(
    upload_setup: UploadSetup,
    limit: str,
    extra: int,
) -> None:
    setup = upload_setup
    if limit == "file":
        setup.app.state.evidence_upload_limits = EvidenceUploadLimits(
            max_file_bytes=len(PNG)
        )
        payloads = [PNG + b"x" * extra]
        error = "evidence_file_too_large"
    elif limit == "bundle":
        setup.app.state.evidence_upload_limits = EvidenceUploadLimits(
            max_bundle_bytes=2 * len(PNG) + 1
        )
        payloads = [PNG, PNG + b"x" * (1 + extra)]
        error = "evidence_bundle_too_large"
    else:
        payloads = [PNG + str(i).encode() for i in range(20 + extra)]
        error = "evidence_file_count_exceeded"
    response = setup.post(payloads)
    if extra:
        code(response, 413, error)
        assert setup.rows() == (0, 0, 0) and setup.storage._objects == {}
    else:
        assert response.status_code == 201, response.text


@pytest.mark.parametrize("payload", [b"", PNG[:32], b"%PDF-1.7\nbroken"])
def test_empty_and_undecodable_media_rejected(
    upload_setup: UploadSetup,
    payload: bytes,
) -> None:
    code(upload_setup.post([payload]), 422, "invalid_evidence_file")
    assert upload_setup.rows() == (0, 0, 0)


@pytest.mark.parametrize("extra", [0, 1])
def test_default_twenty_mib_per_file_boundary(
    upload_setup: UploadSetup, extra: int
) -> None:
    size = 20 * 1024 * 1024 + extra
    response = upload_setup.post([PNG + b"\x00" * (size - len(PNG))])
    if extra:
        code(response, 413, "evidence_file_too_large")
        assert upload_setup.storage._objects == {} and upload_setup.rows() == (0, 0, 0)
    else:
        assert response.status_code == 201, response.text


@pytest.mark.parametrize("extra", [0, 1])
def test_default_hundred_mib_bundle_boundary(
    upload_setup: UploadSetup, extra: int
) -> None:
    size = 20 * 1024 * 1024
    payloads = [PNG + b"\x00" * (size - len(PNG) - 1) + bytes([i]) for i in range(5)]
    if extra:
        payloads.append(b"x")
    response = upload_setup.post(payloads)
    if extra:
        code(response, 413, "evidence_bundle_too_large")
        assert upload_setup.storage._objects == {} and upload_setup.rows() == (0, 0, 0)
    else:
        assert response.status_code == 201, response.text


@pytest.mark.parametrize(
    "actor,expected", [("missing", 401), ("unrelated", 404), ("viewer", 403)]
)
def test_denied_upload_does_not_call_asgi_receive(
    upload_setup: UploadSetup,
    actor: str,
    expected: int,
) -> None:
    setup = upload_setup
    if actor == "viewer":
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                .values(role="viewer")
            )
    subject = setup.other.user_id if actor == "unrelated" else setup.access.user_id
    auth = (
        []
        if actor == "missing"
        else [
            (
                b"authorization",
                ("Bearer " + setup.token_for(subject=str(subject))).encode(),
            )
        ]
    )
    messages: list[Message] = []

    async def receive() -> Any:
        raise AssertionError("Denied upload must not read body")

    async def send(message: Message) -> None:
        messages.append(message)

    asyncio.run(
        setup.app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "server": ("testserver", 80),
                "client": ("127.0.0.1", 5000),
                "root_path": "",
                "query_string": b"",
                "path": f"/api/v1/ledgers/{setup.access.ledger_id}/evidence/bundles",
                "headers": auth + [(b"content-type", b"text/html")],
            },
            receive,
            send,
        )
    )
    assert messages[0]["status"] == expected


def test_upload_uses_typed_result_without_revalidating(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.evidence.contracts import UploadedEvidenceBundle

    def no_revalidation(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Upload response must not be parsed again")

    monkeypatch.setattr(UploadedEvidenceBundle, "model_validate_json", no_revalidation)
    response = upload_setup.post([PNG])
    assert response.status_code == 201
    assert upload_setup.rows() == (1, 1, 1)


def test_upload_serialization_failure_retains_committed_originals(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.evidence.contracts import UploadedEvidenceBundle

    def fail(*args: Any, **kwargs: Any) -> str:
        raise ValueError("Synthetic private serialization failure")

    monkeypatch.setattr(UploadedEvidenceBundle, "model_dump_json", fail)
    response = upload_setup.post([PNG])
    code(response, 500, "internal_error")
    assert "Synthetic" not in response.text
    assert upload_setup.rows() == (1, 1, 1)
    assert len(upload_setup.storage._objects) == 1


def test_unexpected_upload_failure_logs_where_not_what(
    upload_setup: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.evidence import multipart

    async def fail(upload: Any) -> str:
        raise RuntimeError("Synthetic private media failure")

    monkeypatch.setattr(multipart, "validate_evidence_media", fail)
    response = upload_setup.post([PNG])
    code(response, 500, "internal_error")
    assert upload_setup.rows() == (0, 0, 0)
    assert '"event":"request_failed"' in caplog.text
    assert '"status":500,"error":"RuntimeError"' in caplog.text
    site = caplog.text.split('"at":"', 1)[1].split('"', 1)[0]
    ours, innermost = site.split(" > ")
    assert ours.startswith("app/evidence/multipart.py:")
    assert ours.endswith(":prepare_evidence_form")
    assert innermost.startswith("test_evidence_upload_http_postgres.py:")
    assert "Synthetic" not in caplog.text


def photo_sized_png(side: int = 760) -> bytes:
    """An uncompressed PNG larger than Starlette's 1 MiB in-memory spool."""
    row = b"\x00" + bytes(range(256)) * (side * 3 // 256) + b"\x00" * (side * 3 % 256)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(row * side, 0))
        + png_chunk(b"IEND", b"")
    )


def test_photo_sized_upload_stores_exact_bytes(upload_setup: UploadSetup) -> None:
    # Larger files roll over to a disk spool; validation must not disturb its reads.
    photo = photo_sized_png()
    assert len(photo) > 1024 * 1024
    response = upload_setup.post([photo, PNG])
    assert response.status_code == 201, response.text
    files = response.json()["files"]
    assert [f["sha256"] for f in files] == [
        sha256(photo).hexdigest(),
        sha256(PNG).hexdigest(),
    ]
    stored = sorted(data for data, *_ in upload_setup.storage._objects.values())
    assert stored == sorted([PNG, photo])
