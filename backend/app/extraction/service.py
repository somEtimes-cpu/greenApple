"""Private, run-fenced objective extraction; no financial interpretation."""

from uuid import UUID, uuid5

from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.evidence.preprocessing import ImageManifest
from app.evidence.state import EvidenceTransitionConflict, lock_bundle
from app.extraction.contracts import (
    MAX_EXTRACTION_BYTES,
    MAX_EXTRACTION_FILES,
    OCRProvider,
    ProcessedEvidenceFile,
)
from app.extraction.ocr import ExtractionError, ExtractionResult, extract_document
from app.models import AuditEvent, DocumentExtractionRecord, EvidenceFile
from app.models import EvidenceBundleStatus as S
from app.storage import (
    MAX_OBJECT_BYTES,
    EvidenceHashMismatch,
    EvidenceObjectNotFound,
    EvidenceStorage,
    evidence_key,
    verify_hash,
)


def get_latest_extraction_for_bundle(
    *, session: Session, ledger_id: UUID, bundle_id: UUID
) -> DocumentExtractionRecord | None:
    """Internal read: ledger_id must come from server-authorized membership."""
    return session.scalar(
        select(DocumentExtractionRecord)
        .where(
            DocumentExtractionRecord.ledger_id == ledger_id,
            DocumentExtractionRecord.evidence_bundle_id == bundle_id,
        )
        .order_by(
            DocumentExtractionRecord.created_at.desc(),
            DocumentExtractionRecord.id.desc(),
        )
        .limit(1)
    )


def has_extraction_for_run(
    session: Session, ledger_id: UUID, bundle_id: UUID, run_id: UUID
) -> bool:
    return (
        session.scalar(
            select(DocumentExtractionRecord.id).where(
                DocumentExtractionRecord.ledger_id == ledger_id,
                DocumentExtractionRecord.evidence_bundle_id == bundle_id,
                DocumentExtractionRecord.processing_run_id == run_id,
            )
        )
        is not None
    )


def _lock_run(
    session: Session, access: LedgerAccess, bundle_id: UUID, run_id: UUID
) -> None:
    bundle = lock_bundle(session, access, bundle_id)
    if bundle.processing_run_id != run_id or bundle.status != S.EXTRACTING:
        raise EvidenceTransitionConflict


async def _load_inputs(
    engine: Engine,
    storage: EvidenceStorage,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
) -> list[ProcessedEvidenceFile]:
    with Session(engine) as session, session.begin():
        _lock_run(session, access, bundle_id, run_id)
        ids = list(
            session.scalars(
                select(EvidenceFile.id)
                .where(
                    EvidenceFile.ledger_id == access.ledger_id,
                    EvidenceFile.evidence_bundle_id == bundle_id,
                )
                .order_by(EvidenceFile.file_order)
                .limit(MAX_EXTRACTION_FILES + 1)
            )
        )
    if not ids or len(ids) > MAX_EXTRACTION_FILES:
        raise ExtractionError
    files: list[ProcessedEvidenceFile] = []
    total_bytes = 0
    for file_id in ids:
        with Session(engine) as session, session.begin():
            # Membership and the run are checked immediately before each private read.
            _lock_run(session, access, bundle_id, run_id)
            row = session.scalar(
                select(EvidenceFile).where(
                    EvidenceFile.ledger_id == access.ledger_id,
                    EvidenceFile.evidence_bundle_id == bundle_id,
                    EvidenceFile.id == file_id,
                )
            )
            key = evidence_key(
                access=access,
                bundle_id=bundle_id,
                file_id=file_id,
                variant="processing",
            )
            if (
                row is None
                or row.processing_storage_key != key
                or row.original_storage_key is not None
                or row.preprocessing_failure_code is not None
                or row.archival_storage_key is None
                or row.thumbnail_storage_key is None
                or row.byte_size_processing is None
                or not 0 < row.byte_size_processing <= MAX_OBJECT_BYTES
                or total_bytes + row.byte_size_processing > MAX_EXTRACTION_BYTES
            ):
                raise ExtractionError
            metadata = session.scalar(
                select(AuditEvent.metadata_json).where(
                    AuditEvent.id == uuid5(file_id, "evidence.preprocessed"),
                    AuditEvent.ledger_id == access.ledger_id,
                    AuditEvent.resource_id == file_id,
                    AuditEvent.resource_type == "evidence_file",
                    AuditEvent.event_type == "evidence.preprocessed",
                )
            )
            manifest = ImageManifest.model_validate(metadata)
            expected_size, order, media_type = (
                row.byte_size_processing,
                row.file_order,
                row.media_type,
            )
        if media_type != "application/pdf" and manifest.additional_pages:
            raise ExtractionError
        pages = [(manifest.processing, expected_size)] + [
            (page, page.byte_size) for page in manifest.additional_pages
        ]
        if len(files) + len(pages) > MAX_EXTRACTION_FILES:
            raise ExtractionError
        for number, (info, size) in enumerate(pages, start=1):
            if total_bytes + size > MAX_EXTRACTION_BYTES:
                raise ExtractionError
            with Session(engine) as session, session.begin():
                _lock_run(session, access, bundle_id, run_id)
            key = evidence_key(
                access=access,
                bundle_id=bundle_id,
                file_id=file_id,
                variant="processing",
                page_number=number,
            )
            data = await storage.get(access=access, key=key)
            if len(data) != size or len(data) > MAX_OBJECT_BYTES:
                raise ExtractionError
            verify_hash(data, info.sha256)
            total_bytes += len(data)
            files.append(
                ProcessedEvidenceFile(
                    file_id=file_id,
                    file_order=order,
                    page_number=number,
                    media_type="image/png",
                    processing_bytes=data,
                )
            )
    return files


def persist_extraction(
    *,
    engine: Engine,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    provider: OCRProvider,
    result: ExtractionResult,
) -> None:
    metadata = {
        "provider": provider.provider,
        "model_name": provider.model_name,
        "model_version": provider.model_version,
        "extraction_version": provider.extraction_version,
    }
    for name, limit in (
        ("provider", 100),
        ("model_name", 150),
        ("extraction_version", 64),
    ):
        value = metadata[name]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ExtractionError
    version = metadata["model_version"]
    if version is not None and (not isinstance(version, str) or len(version) > 150):
        raise ExtractionError
    with Session(engine) as session, session.begin():
        _lock_run(session, access, bundle_id, run_id)
        session.execute(
            insert(DocumentExtractionRecord)
            .values(
                ledger_id=access.ledger_id,
                evidence_bundle_id=bundle_id,
                processing_run_id=run_id,
                **metadata,
                raw_output=result.raw_output,
                normalized_output=result.normalized_output.model_dump(mode="json"),
            )
            .on_conflict_do_nothing(constraint="uq_document_extractions_run")
        )


async def extract_evidence_bundle(
    *,
    engine: Engine,
    storage: EvidenceStorage,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    provider: OCRProvider,
) -> None:
    with Session(engine) as session, session.begin():
        _lock_run(session, access, bundle_id, run_id)
        if has_extraction_for_run(session, access.ledger_id, bundle_id, run_id):
            return
    try:
        files = await _load_inputs(engine, storage, access, bundle_id, run_id)
        result = await extract_document(provider, files, bundle_id=bundle_id)
        persist_extraction(
            engine=engine,
            access=access,
            bundle_id=bundle_id,
            run_id=run_id,
            provider=provider,
            result=result,
        )
    except (ValidationError, EvidenceHashMismatch, EvidenceObjectNotFound):
        raise ExtractionError from None
