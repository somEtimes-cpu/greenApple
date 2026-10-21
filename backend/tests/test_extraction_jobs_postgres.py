"""Synthetic receipt persistence through the real worker and PostgreSQL boundaries."""

import asyncio
import json
import traceback
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from ocr_fixtures import ADVERSARIAL_TEXT, overlap_fixture, synthetic_fixture
from pypdf import PdfWriter
from rq import Retry
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.auth.ledger import InsufficientLedgerRole
from app.evidence.preprocessing import generate_image_derivatives
from app.evidence.preprocessing_service import preprocess_evidence_file
from app.evidence.processing import request_evidence_processing
from app.evidence.state import EvidenceTransitionConflict, transition_bundle
from app.extraction import ocr
from app.extraction import service as extraction_service
from app.extraction.contracts import DocumentExtraction, ProcessedEvidenceFile
from app.extraction.ocr import ExtractionResult, MockOCRProvider
from app.extraction.service import get_latest_extraction_for_bundle
from app.jobs import evidence
from app.models import (
    AuditEvent,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceFile,
    LedgerMembership,
)
from app.models import EvidenceBundleStatus as S
from app.storage import EvidenceStorageUnavailable
from app.storage.s3 import S3EvidenceStorage

__all__ = ["upload_setup", "job_runtime"]


class CountingMock(MockOCRProvider):
    calls = 0

    async def extract(
        self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
    ) -> DocumentExtraction:
        self.calls += 1
        return await super().extract(bundle_id=bundle_id, files=files)


@dataclass
class ExtractionSetup:
    upload: UploadSetup
    bundle_id: UUID
    run_id: UUID
    provider: CountingMock
    result: DocumentExtraction

    def run(self) -> Retry | None:
        return evidence.preprocess_evidence(
            str(self.upload.access.ledger_id), str(self.bundle_id), str(self.run_id)
        )

    def stage(self) -> None:
        setup = self.upload
        assert evidence._start_run(
            setup.engine, setup.access, self.bundle_id, self.run_id
        )
        with Session(setup.engine) as session:
            ids = list(
                session.scalars(
                    select(EvidenceFile.id).where(
                        EvidenceFile.evidence_bundle_id == self.bundle_id,
                    )
                )
            )
        for file_id in ids:
            asyncio.run(
                preprocess_evidence_file(
                    engine=setup.engine,
                    storage=setup.storage,
                    access=setup.access,
                    file_id=file_id,
                )
            )
        assert evidence._prepare_extraction(
            setup.engine, setup.access, self.bundle_id, self.run_id
        )

    def stored(self) -> DocumentExtractionRecord | None:
        with Session(self.upload.engine) as session:
            return get_latest_extraction_for_bundle(
                session=session,
                ledger_id=self.upload.access.ledger_id,
                bundle_id=self.bundle_id,
            )


@pytest.fixture
def extraction_setup(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> ExtractionSetup:
    setup = job_runtime
    source, result, _ = synthetic_fixture(ADVERSARIAL_TEXT)
    receipt = setup.post([source.processing_bytes]).json()
    bundle_id, file_id = UUID(receipt["id"]), receipt["files"][0]["id"]
    payload = result.model_dump(mode="json")
    for item in [payload["merchant_raw"], payload["total"]]:
        item["sources"] = [file_id]
    for item in payload["items"]:
        item["sources"][0]["evidence_file_id"] = file_id
    result = DocumentExtraction.model_validate(payload)
    processed = generate_image_derivatives(
        data=source.processing_bytes, media_type="image/png"
    )
    provider = CountingMock(
        {(sha256(processed.derivatives["processing"]).hexdigest(),): result}
    )
    monkeypatch.setattr(evidence, "create_ocr_provider", lambda: provider)
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    request_evidence_processing(
        engine=setup.engine, access=setup.access, bundle_id=bundle_id
    )
    with Session(setup.engine) as session:
        run_id = session.scalar(
            select(EvidenceBundle.processing_run_id).where(
                EvidenceBundle.id == bundle_id
            )
        )
    assert run_id is not None
    return ExtractionSetup(setup, bundle_id, run_id, provider, result)


def assert_state(case: ExtractionSetup, status: S, reason: str | None = None) -> None:
    with Session(case.upload.engine) as session:
        row = session.get(EvidenceBundle, case.bundle_id)
        assert row and row.status == status and row.failure_reason == reason
        if status in {S.UPLOADED, S.REVIEW_REQUIRED, S.FAILED}:
            assert row.processing_completed_at is not None


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_job_persists_private_precise_raw_and_normalized_fixture(
    extraction_setup: ExtractionSetup,
    role: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = extraction_setup
    with case.upload.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == case.upload.access.ledger_id,
            )
            .values(role=role)
        )
    assert case.run() is None
    row = case.stored()
    assert row and row.processing_run_id == case.run_id
    assert (
        row.provider,
        row.model_name,
        row.model_version,
        row.extraction_version,
    ) == ("mock", "fixture", "1", "2")
    assert (
        row.raw_output == row.normalized_output == case.result.model_dump(mode="json")
    )
    assert row.raw_output["total"]["value"]["amount"] == "54.7525"
    assert row.raw_output["raw_text"] == ADVERSARIAL_TEXT
    serialized = json.dumps(row.raw_output)
    assert all(
        token not in serialized
        for token in [
            "storage_key",
            "https://",
            "file-0.jpg",
            str(case.upload.access.user_id),
            "processing_bytes",
        ]
    )
    assert "SYNTHETIC" not in repr(row) + caplog.text
    assert_state(case, S.REVIEW_REQUIRED)
    assert case.run() is None and case.provider.calls == 1
    with Session(case.upload.engine) as session:
        assert (
            get_latest_extraction_for_bundle(
                session=session,
                ledger_id=case.upload.other.ledger_id,
                bundle_id=case.bundle_id,
            )
            is None
        )


def test_job_persists_raw_observations_and_resolved_overlap(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    files, result, _ = overlap_fixture()
    receipt = setup.post([file.processing_bytes for file in files]).json()
    bundle_id = UUID(receipt["id"])
    ids = {
        str(file.file_id): stored["id"] for file, stored in zip(files, receipt["files"])
    }
    payload = result.model_dump(mode="json")
    for item in payload["items"]:
        source = item["sources"][0]
        source["evidence_file_id"] = ids[source["evidence_file_id"]]
    result = DocumentExtraction.model_validate(payload)
    signature = tuple(
        sha256(
            generate_image_derivatives(
                data=file.processing_bytes, media_type="image/png"
            ).derivatives["processing"]
        ).hexdigest()
        for file in files
    )
    monkeypatch.setattr(
        evidence, "create_ocr_provider", lambda: MockOCRProvider({signature: result})
    )
    monkeypatch.setattr(
        "app.evidence.processing.enqueue_preprocess_evidence", lambda **kwargs: True
    )
    request_evidence_processing(
        engine=setup.engine, access=setup.access, bundle_id=bundle_id
    )
    with Session(setup.engine) as session:
        run_id = session.scalar(
            select(EvidenceBundle.processing_run_id).where(
                EvidenceBundle.id == bundle_id
            )
        )
    evidence.preprocess_evidence(
        str(setup.access.ledger_id), str(bundle_id), str(run_id)
    )
    with Session(setup.engine) as session:
        stored = get_latest_extraction_for_bundle(
            session=session, ledger_id=setup.access.ledger_id, bundle_id=bundle_id
        )
        assert stored and stored.extraction_version == "2"
        assert stored.raw_output == result.model_dump(mode="json")
        assert len(stored.raw_output["items"]) == 8
        normalized = stored.normalized_output
        assert len(normalized["items"]) == 6
        assert sum(Decimal(item["total_amount"]) for item in normalized["items"]) == (
            Decimal(normalized["subtotal"]["value"]["amount"])
        )
        assert [overlap["status"] for overlap in normalized["overlaps"]] == [
            "merged",
            "merged",
        ]


def test_version_one_rows_remain_readable_and_retries_do_not_rewrite_them(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    assert case.run() is None
    legacy = case.result.model_dump(mode="json")
    legacy.pop("overlaps")
    for item in legacy["items"]:
        item["sources"] = [source["evidence_file_id"] for source in item["sources"]]
    with case.upload.engine.begin() as connection:
        connection.execute(
            update(DocumentExtractionRecord)
            .where(DocumentExtractionRecord.evidence_bundle_id == case.bundle_id)
            .values(extraction_version="1", raw_output=legacy, normalized_output=legacy)
        )
    assert case.run() is None and case.provider.calls == 1
    stored = case.stored()
    assert stored and stored.extraction_version == "1"
    assert stored.raw_output == stored.normalized_output == legacy


def test_retry_after_insert_skips_provider_and_storage(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = extraction_setup
    persist = extraction_service.persist_extraction

    def lost_ack(**kwargs: Any) -> None:
        persist(**kwargs)
        raise OperationalError(None, None, RuntimeError("private commit sentinel"))

    monkeypatch.setattr(extraction_service, "persist_extraction", lost_ack)
    assert isinstance(case.run(), Retry)
    assert case.stored() is not None
    assert_state(case, S.EXTRACTING)

    async def forbidden(*args: Any) -> Any:
        pytest.fail("stored extraction must finish without storage")

    monkeypatch.setattr(S3EvidenceStorage, "open", forbidden)
    assert case.run() is None
    assert case.provider.calls == 1
    assert_state(case, S.REVIEW_REQUIRED)
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(select(func.count()).select_from(DocumentExtractionRecord))
            == 1
        )


@pytest.mark.parametrize("failure", ["invalid", "provider"])
def test_deterministic_failure_is_terminal_without_private_errors(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    case = extraction_setup

    async def fail(**kwargs: Any) -> DocumentExtraction:
        if failure == "provider":
            raise RuntimeError("SYNTHETIC PRIVATE PROVIDER TEXT")
        return DocumentExtraction.model_construct(raw_text=123)

    monkeypatch.setattr(case.provider, "extract", fail)
    monkeypatch.setattr(ocr, "PROVIDER_TIMEOUT_SECONDS", 0.001)
    with pytest.raises(evidence.EvidenceJobFailed) as caught:
        case.run()
    assert_state(case, S.FAILED, "extraction_failed")
    assert case.stored() is None
    assert "SYNTHETIC" not in caplog.text + "".join(
        traceback.format_exception(caught.value)
    )


@pytest.mark.parametrize("failure", ["unavailable", "timeout"])
@pytest.mark.parametrize("recover", [False, True])
def test_provider_transient_failure_retries_then_recovers_or_fails(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
    recover: bool,
) -> None:
    case = extraction_setup
    original = case.provider.extract

    async def fail(**kwargs: Any) -> DocumentExtraction:
        if failure == "timeout":
            await asyncio.sleep(10)
        raise ocr.ExtractionUnavailable from None

    monkeypatch.setattr(case.provider, "extract", fail)
    monkeypatch.setattr(ocr, "PROVIDER_TIMEOUT_SECONDS", 0.001)
    for attempt in range(3):
        monkeypatch.setattr(
            evidence,
            "get_current_job",
            lambda: SimpleNamespace(number_of_retries=attempt),
        )
        if attempt < 2:
            retry = case.run()
            assert (
                isinstance(retry, Retry)
                and retry.max == 2
                and retry.intervals == [10, 30]
            )
            assert_state(case, S.EXTRACTING)
            assert case.stored() is None
            with Session(case.upload.engine) as session:
                bundle = session.get(EvidenceBundle, case.bundle_id)
                assert bundle and bundle.processing_run_id == case.run_id
                assert bundle.processing_completed_at is None
        elif recover:
            monkeypatch.setattr(case.provider, "extract", original)
            assert case.run() is None
            assert_state(case, S.REVIEW_REQUIRED)
            assert case.stored() is not None
        else:
            with pytest.raises(
                evidence.EvidenceJobFailed, match="^extraction_failed$"
            ) as caught:
                case.run()
            assert_state(case, S.FAILED, "extraction_failed")
            assert case.stored() is None
            assert "SYNTHETIC" not in "".join(traceback.format_exception(caught.value))
    assert "SYNTHETIC" not in caplog.text
    with Session(case.upload.engine) as session:
        assert session.scalar(select(EvidenceFile.preprocessing_failure_code)) is None


def test_stale_run_cannot_insert_or_transition(
    extraction_setup: ExtractionSetup,
) -> None:
    case = extraction_setup
    case.stage()
    stale = uuid4()
    with pytest.raises(EvidenceTransitionConflict):
        extraction_service.persist_extraction(
            engine=case.upload.engine,
            access=case.upload.access,
            bundle_id=case.bundle_id,
            run_id=stale,
            provider=case.provider,
            result=ExtractionResult(case.result.model_dump(mode="json"), case.result),
        )
    with (
        Session(case.upload.engine) as session,
        session.begin(),
        pytest.raises(EvidenceTransitionConflict),
    ):
        transition_bundle(
            session=session,
            access=case.upload.access,
            bundle_id=case.bundle_id,
            run_id=stale,
            expected=S.EXTRACTING,
            target=S.UPLOADED,
        )
    assert case.stored() is None
    assert case.provider.calls == 0
    assert_state(case, S.EXTRACTING)


def test_conflict_safe_insert_is_immutable(extraction_setup: ExtractionSetup) -> None:
    case = extraction_setup
    case.stage()
    for result in (case.result, DocumentExtraction()):
        extraction_service.persist_extraction(
            engine=case.upload.engine,
            access=case.upload.access,
            bundle_id=case.bundle_id,
            run_id=case.run_id,
            provider=case.provider,
            result=ExtractionResult(result.model_dump(mode="json"), result),
        )
    stored = case.stored()
    assert stored and stored.normalized_output == case.result.model_dump(mode="json")


@pytest.mark.parametrize("change", ["revoked", "replaced_run"])
def test_authority_and_run_rechecked_after_provider_call(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    case = extraction_setup
    newer = uuid4()

    async def provider(**kwargs: Any) -> DocumentExtraction:
        with Session(case.upload.engine) as session, session.begin():
            session.connection().exec_driver_sql("SET LOCAL lock_timeout = '1s'")
            if change == "revoked":
                session.execute(
                    update(LedgerMembership)
                    .where(
                        LedgerMembership.ledger_id == case.upload.access.ledger_id,
                    )
                    .values(role="viewer")
                )
            else:
                transition_bundle(
                    session=session,
                    access=case.upload.access,
                    bundle_id=case.bundle_id,
                    run_id=case.run_id,
                    expected=S.EXTRACTING,
                    target=S.FAILED,
                )
                transition_bundle(
                    session=session,
                    access=case.upload.access,
                    bundle_id=case.bundle_id,
                    run_id=case.run_id,
                    new_run_id=newer,
                    expected=S.FAILED,
                    target=S.QUEUED,
                )
        return case.result

    monkeypatch.setattr(case.provider, "extract", provider)
    assert case.run() is None
    assert case.stored() is None
    assert_state(case, S.EXTRACTING if change == "revoked" else S.QUEUED)


def test_pdf_only_rasterizes_before_provider_and_enters_extracting(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    output = BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    pdf.write(output)
    receipt = setup.post([output.getvalue()]).json()
    run_id = uuid4()
    with setup.engine.begin() as connection:
        connection.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == UUID(receipt["id"]))
            .values(status=S.QUEUED, processing_run_id=run_id)
        )
    calls: list[list[ProcessedEvidenceFile]] = []

    class PDFProvider(MockOCRProvider):
        async def extract(
            self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
        ) -> DocumentExtraction:
            calls.append(files)
            assert len(files) == 1 and files[0].media_type == "image/png"
            assert files[0].processing_bytes.startswith(b"\x89PNG")
            return DocumentExtraction()

    monkeypatch.setattr(evidence, "create_ocr_provider", PDFProvider)
    assert (
        evidence.preprocess_evidence(
            str(setup.access.ledger_id), receipt["id"], str(run_id)
        )
        is None
    )
    assert len(calls) == 1
    with Session(setup.engine) as session:
        assert session.scalar(select(DocumentExtractionRecord.id)) is not None


@pytest.mark.parametrize("boundary", ["storage", "database"])
def test_transient_extraction_errors_use_three_attempts(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    case = extraction_setup
    case.stage()

    async def unavailable(**kwargs: Any) -> bytes:
        raise EvidenceStorageUnavailable("private object sentinel")

    def database_down(**kwargs: Any) -> None:
        raise OperationalError(None, None, RuntimeError("private SQL sentinel"))

    if boundary == "storage":
        monkeypatch.setattr(case.upload.storage, "get", unavailable)
    else:
        monkeypatch.setattr(extraction_service, "persist_extraction", database_down)
    for attempt in range(3):
        monkeypatch.setattr(
            evidence,
            "get_current_job",
            lambda: SimpleNamespace(number_of_retries=attempt),
        )
        if attempt < 2:
            assert isinstance(case.run(), Retry)
            assert_state(case, S.EXTRACTING)
        else:
            with pytest.raises(evidence.EvidenceJobFailed):
                case.run()
    assert_state(case, S.FAILED, "extraction_failed")
    assert case.stored() is None
    with Session(case.upload.engine) as session:
        assert session.scalar(select(EvidenceFile.preprocessing_failure_code)) is None


@pytest.mark.parametrize("corruption", ["key", "manifest", "hash", "size", "total"])
def test_only_bounded_verified_processing_inputs_reach_provider(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    corruption: str,
) -> None:
    case = extraction_setup
    case.stage()
    with Session(case.upload.engine) as session, session.begin():
        row = session.scalar(
            select(EvidenceFile).where(
                EvidenceFile.evidence_bundle_id == case.bundle_id
            )
        )
        assert row and row.processing_storage_key and row.byte_size_processing
        if corruption == "key":
            row.processing_storage_key = row.thumbnail_storage_key
        elif corruption == "manifest":
            session.execute(
                delete(AuditEvent).where(
                    AuditEvent.event_type == "evidence.preprocessed"
                )
            )
        elif corruption == "hash":
            data, media = case.upload.storage._objects[row.processing_storage_key]
            case.upload.storage._objects[row.processing_storage_key] = (
                b"x" * len(data),
                media,
            )
        elif corruption == "size":
            row.byte_size_processing = 20 * 1024 * 1024 + 1
        else:
            monkeypatch.setattr(
                extraction_service, "MAX_EXTRACTION_BYTES", row.byte_size_processing - 1
            )
    with pytest.raises(evidence.EvidenceJobFailed):
        case.run()
    assert case.provider.calls == 0 and case.stored() is None
    assert_state(case, S.FAILED, "extraction_failed")


def test_membership_rechecked_between_each_private_read(
    job_runtime: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = job_runtime
    receipt = setup.post([PNG, PNG + b"second"]).json()
    bundle_id, run_id = UUID(receipt["id"]), uuid4()
    assert evidence._start_run(setup.engine, setup.access, bundle_id, run_id)
    for file in receipt["files"]:
        asyncio.run(
            preprocess_evidence_file(
                engine=setup.engine,
                storage=setup.storage,
                access=setup.access,
                file_id=UUID(file["id"]),
            )
        )
    assert evidence._prepare_extraction(setup.engine, setup.access, bundle_id, run_id)
    read = setup.storage.get
    keys: list[str] = []

    async def revoke(**kwargs: Any) -> bytes:
        keys.append(kwargs["key"])
        assert "/processing/" in keys[-1]
        # Committing a membership change here also proves no read transaction spans IO.
        with setup.engine.begin() as connection:
            connection.execute(
                update(LedgerMembership)
                .where(LedgerMembership.ledger_id == setup.access.ledger_id)
                .values(role="viewer")
            )
        return await read(**kwargs)

    monkeypatch.setattr(setup.storage, "get", revoke)
    with pytest.raises(InsufficientLedgerRole):
        asyncio.run(
            extraction_service.extract_evidence_bundle(
                engine=setup.engine,
                storage=setup.storage,
                access=setup.access,
                bundle_id=bundle_id,
                run_id=run_id,
                provider=MockOCRProvider(),
            )
        )
    assert len(keys) == 1
    with Session(setup.engine) as session:
        assert session.scalar(select(DocumentExtractionRecord.id)) is None


@pytest.mark.parametrize("stored", [False, True])
def test_process_recovers_terminal_extraction_without_skipping_result(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    stored: bool,
) -> None:
    case = extraction_setup
    case.stage()
    if stored:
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
    calls = []

    def enqueue(**kwargs: Any) -> bool:
        calls.append(kwargs["run_id"])
        return bool(kwargs["run_id"] != case.run_id)

    monkeypatch.setattr("app.evidence.processing.enqueue_preprocess_evidence", enqueue)
    result = request_evidence_processing(
        engine=case.upload.engine, access=case.upload.access, bundle_id=case.bundle_id
    )
    assert result.status == S.QUEUED
    assert len(calls) == 2
    assert case.provider.calls == (1 if stored else 0)
