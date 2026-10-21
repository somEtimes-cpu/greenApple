"""PDF pages cross the existing ledger, storage, job and persistence boundaries."""

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from gemini_fixtures import synthetic_case
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_preprocessing_postgres import file_row, preprocess, uploaded
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_gemini_extraction import MODEL, FakeClient, provider

from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
from app.evidence.preprocessing_service import preprocess_evidence_file
from app.evidence.processing import files_need_processing, request_evidence_processing
from app.evidence.service import EvidenceNotFound
from app.extraction.ocr import ExtractionError
from app.extraction.service import _load_inputs, extract_evidence_bundle
from app.jobs import evidence
from app.models import (
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceFile,
    LedgerMembership,
)
from app.models import EvidenceBundleStatus as S
from app.storage import EvidenceHashMismatch, EvidenceStorageUnavailable, evidence_key

__all__ = ["upload_setup", "job_runtime"]


def staged(setup: UploadSetup) -> tuple[EvidenceFile, UUID]:
    row = uploaded(setup, synthetic_case("utility_pdf")[0])
    asyncio.run(preprocess(setup, row.id))
    run_id = uuid4()
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == row.evidence_bundle_id)
            .values(status=S.EXTRACTING, processing_run_id=run_id)
        )
    return file_row(setup, row.id), run_id


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_pdf_pipeline_persists_gemini_metadata_and_processing_bytes_only(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    setup = job_runtime
    data, _, payload = synthetic_case("utility_pdf")
    receipt = setup.post([data]).json()
    bundle_id, file_id = UUID(receipt["id"]), UUID(receipt["files"][0]["id"])
    for name in ("merchant_raw", "date_raw", "total"):
        payload[name]["sources"] = [str(file_id)]
    payload["items"][0]["sources"][0]["evidence_file_id"] = str(file_id)
    client = FakeClient(json.dumps(payload))
    monkeypatch.setattr(evidence, "create_ocr_provider", lambda: provider(client))
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role=role)
        )
    with Session(setup.engine) as session:
        assert files_need_processing(session, setup.access.ledger_id, bundle_id)
    assert (
        request_evidence_processing(
            engine=setup.engine, access=setup.access, bundle_id=bundle_id
        ).status
        == S.QUEUED
    )
    with Session(setup.engine) as session:
        run_id = session.scalar(
            select(EvidenceBundle.processing_run_id).where(
                EvidenceBundle.id == bundle_id
            )
        )
    assert run_id
    assert (
        evidence.preprocess_evidence(
            str(setup.access.ledger_id), str(bundle_id), str(run_id)
        )
        is None
    )
    row = file_row(setup, file_id)
    assert row.original_storage_key is None
    parts = client.calls[0]["contents"].parts
    assert len(parts) == 6
    for number in (1, 2):
        key = evidence_key(
            access=setup.access,
            bundle_id=bundle_id,
            file_id=file_id,
            variant="processing",
            page_number=number,
        )
        assert (
            parts[3 * (number - 1) + 1].inline_data.data
            == setup.storage._objects[key][0]
        )
        assert setup.storage._objects[key][0] != data
    with Session(setup.engine) as session:
        record = session.scalars(select(DocumentExtractionRecord)).one()
        assert (
            record.provider,
            record.model_name,
            record.model_version,
            record.extraction_version,
        ) == ("gemini", MODEL, MODEL, "2")
        assert record.raw_output["raw_text"] == payload["raw_text"]
        assert not files_need_processing(session, setup.access.ledger_id, bundle_id)
    assert (
        evidence.preprocess_evidence(
            str(setup.access.ledger_id), str(bundle_id), str(run_id)
        )
        is None
    )
    assert len(client.calls) == 1


@pytest.mark.parametrize("boundary", ["write", "verify", "retire"])
def test_pdf_second_page_failure_retains_original_and_resumes(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    setup = upload_setup
    row = uploaded(setup, synthetic_case("utility_pdf")[0])
    page_key = evidence_key(
        access=setup.access,
        bundle_id=row.evidence_bundle_id,
        file_id=row.id,
        variant="processing",
        page_number=2,
    )
    put, get, remove = (
        setup.storage.put_private,
        setup.storage.get,
        setup.storage.delete,
    )

    async def fail_put(**kwargs: Any) -> None:
        await put(**kwargs)
        if kwargs["key"] == page_key:
            raise EvidenceStorageUnavailable

    async def corrupt(**kwargs: Any) -> bytes:
        result = await get(**kwargs)
        return b"x" * len(result) if kwargs["key"] == page_key else result

    async def fail_delete(**kwargs: Any) -> None:
        raise EvidenceStorageUnavailable

    monkeypatch.setattr(
        setup.storage,
        {"write": "put_private", "verify": "get", "retire": "delete"}[boundary],
        {"write": fail_put, "verify": corrupt, "retire": fail_delete}[boundary],
    )
    with pytest.raises((EvidenceStorageUnavailable, EvidenceHashMismatch)):
        asyncio.run(preprocess(setup, row.id))
    assert row.original_storage_key in setup.storage._objects
    assert file_row(setup, row.id).original_storage_key
    monkeypatch.setattr(setup.storage, "put_private", put)
    monkeypatch.setattr(setup.storage, "get", get)
    monkeypatch.setattr(setup.storage, "delete", remove)
    asyncio.run(preprocess(setup, row.id))
    assert file_row(setup, row.id).original_storage_key is None
    assert page_key in setup.storage._objects


@pytest.mark.parametrize("change", ["corrupt", "revoked", "foreign", "oversize_count"])
def test_pdf_extraction_checks_every_page_before_provider(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    setup = upload_setup
    row, run_id = staged(setup)
    key = evidence_key(
        access=setup.access,
        bundle_id=row.evidence_bundle_id,
        file_id=row.id,
        variant="processing",
        page_number=2,
    )
    client = FakeClient()
    reads: list[str] = []
    original = setup.storage.get

    async def read(**kwargs: Any) -> bytes:
        reads.append(kwargs["key"])
        result = await original(**kwargs)
        if change == "revoked":
            with setup.engine.begin() as connection:
                connection.execute(
                    delete(LedgerMembership).where(
                        LedgerMembership.ledger_id == setup.access.ledger_id
                    )
                )
        return (
            b"x" * len(result)
            if change == "corrupt" and kwargs["key"] == key
            else result
        )

    monkeypatch.setattr(setup.storage, "get", read)
    if change == "oversize_count":
        monkeypatch.setattr("app.extraction.service.MAX_EXTRACTION_FILES", 1)
    with pytest.raises((ExtractionError, LedgerNotFound, EvidenceNotFound)):
        asyncio.run(
            extract_evidence_bundle(
                engine=setup.engine,
                storage=setup.storage,
                access=setup.other if change == "foreign" else setup.access,
                bundle_id=row.evidence_bundle_id,
                run_id=run_id,
                provider=provider(client),
            )
        )
    assert not client.calls
    if change == "revoked":
        assert len(reads) == 1 and key not in reads
    if change in {"foreign", "oversize_count"}:
        assert not reads


@pytest.mark.parametrize("denial", ["foreign", "viewer"])
def test_pdf_preprocessing_authorization_precedes_storage(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch, denial: str
) -> None:
    setup = upload_setup
    row = uploaded(setup, synthetic_case("utility_pdf")[0])
    access = (
        setup.other
        if denial == "foreign"
        else setup.access.model_copy(update={"role": "viewer"})
    )

    async def forbidden(**kwargs: Any) -> bytes:
        pytest.fail("unauthorized PDF storage read")

    monkeypatch.setattr(setup.storage, "get", forbidden)
    with pytest.raises((EvidenceNotFound, InsufficientLedgerRole)):
        asyncio.run(
            preprocess_evidence_file(
                engine=setup.engine,
                storage=setup.storage,
                access=access,
                file_id=row.id,
            )
        )


def test_pdf_input_page_order_is_stable(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    row, run_id = staged(setup)
    files = asyncio.run(
        _load_inputs(
            setup.engine, setup.storage, setup.access, row.evidence_bundle_id, run_id
        )
    )
    assert [file.file_id for file in files] == [row.id, row.id]
    assert [file.page_number for file in files] == [1, 2]
    assert files[0].processing_bytes != files[1].processing_bytes
