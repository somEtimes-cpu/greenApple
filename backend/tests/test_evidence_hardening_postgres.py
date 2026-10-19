"""Malicious evidence stays private data at browser, OCR and logging boundaries."""

import asyncio
import json
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import pytest
from ocr_fixtures import ADVERSARIAL_TEXT
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_media_validation import pdf
from test_evidence_upload_http_postgres import PNG, UploadSetup, code, upload_setup
from test_evidence_viewer_http_postgres import get, process_upload
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup

from app.auth.ledger import LedgerAccess
from app.evidence import http as evidence_http
from app.evidence.reads import EvidenceContent
from app.extraction import service as extraction_service
from app.extraction.ocr import ExtractionError
from app.jobs.evidence import EvidenceJobFailed
from app.models import AuditEvent, EvidenceBundle, EvidenceFile

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


@pytest.mark.parametrize("document", [False, True])
def test_no_download_variant_or_route_reads_original(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, document: bool
) -> None:
    setup = upload_setup
    receipt = setup.post([pdf() if document else PNG]).json()
    file_id = UUID(receipt["files"][0]["id"])
    original_key = next(iter(setup.storage._objects))
    read = setup.storage.get
    reads: list[str] = []

    async def checked_read(*, access: LedgerAccess, key: str) -> bytes:
        reads.append(key)
        assert key != original_key
        return await read(access=access, key=key)

    for processed in (False, True):
        if processed:
            process_upload(setup, receipt)
        with monkeypatch.context() as patch:
            patch.setattr(setup.storage, "get", checked_read)
            for variant in (
                "original",
                "original_storage_key",
                "processing",
                "thumb",
                "",
                "../original",
                "archival/../original",
                original_key,
            ):
                response = get(
                    setup,
                    f"files/{file_id}/download?" + urlencode({"variant": variant}),
                )
                code(response, 422, "validation_error")
            for suffix in ("original", "processing", "download/original"):
                assert get(setup, f"files/{file_id}/{suffix}").status_code == 404
            for query in ("", "?variant=archival", "?variant=thumbnail"):
                response = get(setup, f"files/{file_id}/download{query}")
                assert response.status_code == (
                    200 if processed and not document else 404
                )
        if not processed or document:
            assert reads == []
    with Session(setup.engine) as session:
        row = session.get(EvidenceFile, file_id)
        assert row
        assert reads == (
            []
            if document
            else [row.archival_storage_key] * 2 + [row.thumbnail_storage_key]
        )


def test_pdf_response_is_always_a_fixed_attachment(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    receipt = setup.post([pdf()]).json()
    file_id = UUID(receipt["files"][0]["id"])
    # Defensive response contract only; real PDF downloads remain denied above.
    monkeypatch.setattr(
        evidence_http,
        "get_evidence_content_for_ledger",
        lambda **kwargs: EvidenceContent(
            key="synthetic-derivative", media_type="application/pdf"
        ),
    )

    async def content(**kwargs: Any) -> bytes:
        return pdf()

    monkeypatch.setattr(setup.storage, "get", content)
    response = get(setup, f"files/{file_id}/download")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert (
        response.headers["content-disposition"] == 'attachment; filename="evidence.pdf"'
    )
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "tamper", [None, "original_retained", "original_key", "missing"]
)
def test_load_inputs_reads_only_verified_processing_keys(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    tamper: str | None,
) -> None:
    case = extraction_setup
    setup = case.upload
    original_key = next(iter(setup.storage._objects))
    case.stage()
    document = setup.post([pdf()]).json()
    with Session(setup.engine) as session, session.begin():
        row = session.scalars(
            select(EvidenceFile).where(
                EvidenceFile.evidence_bundle_id == case.bundle_id
            )
        ).one()
        expected_key = row.processing_storage_key
        if tamper == "original_retained":
            row.original_storage_key = original_key
        elif tamper == "original_key":
            row.processing_storage_key = original_key
        elif tamper == "missing":
            row.processing_storage_key = None
        pdf_row = session.get(EvidenceFile, UUID(document["files"][0]["id"]))
        assert pdf_row
        pdf_row.evidence_bundle_id, pdf_row.file_order = case.bundle_id, 1
    read = setup.storage.get
    reads: list[str] = []

    async def checked_read(*, access: LedgerAccess, key: str) -> bytes:
        reads.append(key)
        assert key == expected_key and key != original_key
        return await read(access=access, key=key)

    monkeypatch.setattr(setup.storage, "get", checked_read)
    operation = extraction_service._load_inputs(
        setup.engine, setup.storage, setup.access, case.bundle_id, case.run_id
    )
    if tamper:
        with pytest.raises(ExtractionError):
            asyncio.run(operation)
        assert reads == []
    else:
        inputs = asyncio.run(operation)
        assert reads == [expected_key]
        assert len(inputs) == 1 and inputs[0].media_type == "image/png"


def test_adversarial_text_persists_byte_for_byte_without_status_or_metadata_changes(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    case.stage()
    with Session(case.upload.engine) as session:
        before = session.execute(select(EvidenceBundle.__table__)).mappings().all()
        audit_before = session.execute(select(AuditEvent.__table__)).mappings().all()
    asyncio.run(
        extraction_service.extract_evidence_bundle(
            engine=case.upload.engine,
            storage=case.upload.storage,
            access=case.upload.access,
            bundle_id=case.bundle_id,
            run_id=case.run_id,
            provider=case.provider,
        )
    )
    row = case.stored()
    assert row
    for payload in (row.raw_output, row.normalized_output):
        assert payload["raw_text"].encode("utf-8") == ADVERSARIAL_TEXT.encode("utf-8")
        assert payload["items"][0]["sources"][0]["raw_text"] == ADVERSARIAL_TEXT
    assert (
        row.provider,
        row.model_name,
        row.model_version,
        row.extraction_version,
    ) == ("mock", "fixture", "1", "2")
    with Session(case.upload.engine) as session:
        assert (
            session.execute(select(EvidenceBundle.__table__)).mappings().all() == before
        )
        assert (
            session.execute(select(AuditEvent.__table__)).mappings().all()
            == audit_before
        )


@pytest.mark.parametrize("stage", ["decode", "extraction"])
def test_failure_logs_contain_only_fixed_codes_and_resource_ids(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    stage: str,
) -> None:
    case = extraction_setup
    secret = (
        "file-0.jpg "
        + ADVERSARIAL_TEXT
        + " 54.7525 "
        + next(iter(case.upload.storage._objects))
    )

    def failed_decode(**kwargs: Any) -> Any:
        raise ValueError(secret)

    async def failed_extraction(**kwargs: Any) -> Any:
        raise ValueError(secret)

    if stage == "decode":
        monkeypatch.setattr(
            "app.evidence.preprocessing_service.generate_image_derivatives",
            failed_decode,
        )
    else:
        monkeypatch.setattr(case.provider, "extract", failed_extraction)
    caplog.clear()
    with pytest.raises(EvidenceJobFailed):
        case.run()
    messages = [record for record in caplog.records if record.name.startswith("app.")]
    assert messages
    for record in messages:
        assert record.exc_info is None and record.stack_info is None
        message = record.getMessage()
        if record.name == "app.evidence.preprocessing_service":
            assert message.startswith("evidence_preprocessing_failed file_id=")
            UUID(message.removeprefix("evidence_preprocessing_failed file_id="))
        else:
            fields = json.loads(message)
            assert set(fields) == {"event", "ledger_id", "bundle_id", "reason_code"}
            assert fields["event"] in {
                "evidence_preprocessing_failed",
                "evidence_extraction_failed",
                "evidence_job_failed",
            }
            assert fields["reason_code"] in {
                "processing_failed",
                "extraction_failed",
                "preprocessing_failed",
            }
            assert fields["ledger_id"] == str(case.upload.access.ledger_id)
            assert fields["bundle_id"] == str(case.bundle_id)
    assert all(
        value not in caplog.text
        for value in ("file-0.jpg", ADVERSARIAL_TEXT, "54.7525", "ledgers/")
    )
