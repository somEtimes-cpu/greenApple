"""Publish verified private derivatives before retiring a single original."""

import asyncio
import logging
from uuid import UUID, uuid5

from sqlalchemy import BigInteger, Connection, Engine, cast, func, select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.evidence.media_worker import ImageVariant
from app.evidence.preprocessing import (
    EvidencePreprocessingError,
    ImageManifest,
    ProcessedImage,
    generate_image_derivatives,
)
from app.evidence.service import EvidenceNotFound
from app.evidence.state import lock_bundle
from app.models import AuditEvent, EvidenceFile, LedgerMembership
from app.storage import (
    MAX_OBJECT_BYTES,
    EvidenceStorage,
    EvidenceStorageUnavailable,
    EvidenceVariant,
    evidence_key,
    verify_hash,
)

_FIELDS: dict[ImageVariant, str] = {
    "archival": "archival_storage_key",
    "processing": "processing_storage_key",
    "thumb": "thumbnail_storage_key",
}
logger = logging.getLogger(__name__)


class EvidencePreprocessingBusy(Exception):
    """Another invocation owns this file; retry later."""


def _authorized_file(
    session: Session, access: LedgerAccess, file_id: UUID
) -> EvidenceFile:
    session.connection().exec_driver_sql("SET LOCAL lock_timeout = '5s'")
    session.connection().exec_driver_sql("SET LOCAL statement_timeout = '10s'")
    role = session.scalar(
        select(LedgerMembership.role)
        .where(
            LedgerMembership.ledger_id == access.ledger_id,
            LedgerMembership.user_id == access.user_id,
        )
        .with_for_update(read=True)
    )
    if role is None:
        raise LedgerNotFound
    current = LedgerAccess.model_validate(
        {
            "user_id": access.user_id,
            "ledger_id": access.ledger_id,
            "role": role,
        }
    )
    require_minimum_role(access=current, minimum_role="editor")
    row = session.scalar(
        select(EvidenceFile).where(
            EvidenceFile.ledger_id == access.ledger_id,
            EvidenceFile.id == file_id,
        )
    )
    if row is None:
        raise EvidenceNotFound
    fields: dict[EvidenceVariant, str] = {
        variant: field for variant, field in _FIELDS.items()
    }
    fields["original"] = "original_storage_key"
    for variant, field in fields.items():
        key = getattr(row, field)
        if key is not None and key != evidence_key(
            access=access,
            bundle_id=row.evidence_bundle_id,
            file_id=file_id,
            variant=variant,
        ):
            raise EvidencePreprocessingError
    return row


def _read_file(
    connection: Connection, access: LedgerAccess, file_id: UUID
) -> EvidenceFile:
    with Session(connection, expire_on_commit=False) as session, session.begin():
        return _authorized_file(session, access, file_id)


def _manifest(session: Session, access: LedgerAccess, file_id: UUID) -> ImageManifest:
    metadata = session.scalar(
        select(AuditEvent.metadata_json).where(
            # Indexed lookup and uniqueness without scanning a ledger's history.
            AuditEvent.id == uuid5(file_id, "evidence.preprocessed"),
            AuditEvent.ledger_id == access.ledger_id,
            AuditEvent.resource_type == "evidence_file",
            AuditEvent.resource_id == file_id,
            AuditEvent.event_type == "evidence.preprocessed",
        )
    )
    if metadata is None:
        raise EvidencePreprocessingError
    return ImageManifest.model_validate(metadata)


async def _verify_stored(
    storage: EvidenceStorage,
    access: LedgerAccess,
    row: EvidenceFile,
    manifest: ImageManifest,
) -> None:
    for variant, field in _FIELDS.items():
        key = getattr(row, field)
        if key is None:
            raise EvidencePreprocessingError
        data = await storage.get(access=access, key=key)
        if not data or len(data) > MAX_OBJECT_BYTES:
            raise EvidencePreprocessingError
        verify_hash(data, manifest.derivative(variant).sha256)
    for number, page in enumerate(manifest.additional_pages, start=2):
        key = evidence_key(
            access=access,
            bundle_id=row.evidence_bundle_id,
            file_id=row.id,
            variant="processing",
            page_number=number,
        )
        data = await storage.get(access=access, key=key)
        if len(data) != page.byte_size:
            raise EvidencePreprocessingError
        verify_hash(data, page.sha256)


def _publish(
    connection: Connection,
    access: LedgerAccess,
    row: EvidenceFile,
    image: ProcessedImage,
) -> None:
    with Session(connection) as session, session.begin():
        current = _authorized_file(session, access, row.id)
        if (
            current.sha256 != row.sha256
            or current.original_storage_key != row.original_storage_key
        ):
            raise EvidencePreprocessingError
        for variant, field in _FIELDS.items():
            setattr(
                current,
                field,
                evidence_key(
                    access=access,
                    bundle_id=current.evidence_bundle_id,
                    file_id=row.id,
                    variant=variant,
                ),
            )
        current.source_width = image.manifest.source_width
        current.source_height = image.manifest.source_height
        current.byte_size_archival = len(image.derivatives["archival"])
        current.byte_size_processing = len(image.derivatives["processing"])
        current.updated_at = func.now()
        session.add(
            AuditEvent(
                id=uuid5(row.id, "evidence.preprocessed"),
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                resource_type="evidence_file",
                resource_id=row.id,
                event_type="evidence.preprocessed",
                metadata_json=image.manifest.model_dump(),
            )
        )
    # Any failure, including a lost commit acknowledgement, exits before deletion.


async def _retire_original(
    connection: Connection,
    storage: EvidenceStorage,
    access: LedgerAccess,
    file_id: UUID,
) -> None:
    with Session(connection, expire_on_commit=False) as session, session.begin():
        row = _authorized_file(session, access, file_id)
        manifest = _manifest(session, access, file_id)
    await _verify_stored(storage, access, row, manifest)
    # Only this bounded delete/absence check holds membership against revocation.
    with Session(connection) as session, session.begin():
        current = _authorized_file(session, access, file_id)
        if current.original_storage_key is None:
            return
        key = current.original_storage_key
        await storage.delete(access=access, key=key)
        if await storage.exists(access=access, key=key):
            raise EvidenceStorageUnavailable
        current.original_storage_key = None
        current.updated_at = func.now()
        session.add(
            AuditEvent(
                id=uuid5(file_id, "evidence.original_deleted"),
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                resource_type="evidence_file",
                resource_id=file_id,
                event_type="evidence.original_deleted",
                metadata_json=None,
            )
        )


async def _preprocess_locked(
    connection: Connection,
    storage: EvidenceStorage,
    access: LedgerAccess,
    file_id: UUID,
) -> None:
    row = _read_file(connection, access, file_id)
    if row.preprocessing_failure_code is not None:
        return
    published = [getattr(row, field) is not None for field in _FIELDS.values()]
    if all(published) and row.original_storage_key is None:
        return
    if any(published) and not all(published):
        raise EvidencePreprocessingError
    if not all(published):
        if row.original_storage_key is None:
            raise EvidencePreprocessingError
        data = await storage.get(access=access, key=row.original_storage_key)
        if len(data) != row.byte_size_original or len(data) > MAX_OBJECT_BYTES:
            raise EvidencePreprocessingError
        verify_hash(data, row.sha256)
        image = generate_image_derivatives(data=data, media_type=row.media_type)
        _read_file(connection, access, file_id)
        for variant, output in image.derivatives.items():
            key = evidence_key(
                access=access,
                bundle_id=row.evidence_bundle_id,
                file_id=file_id,
                variant=variant,
            )
            await storage.put_private(
                access=access,
                key=key,
                data=output,
                sha256=image.manifest.derivative(variant).sha256,
                media_type=(
                    "image/png"
                    if variant == "processing"
                    else "application/pdf"
                    if variant == "archival" and row.media_type == "application/pdf"
                    else "image/webp"
                ),
            )
            setattr(row, _FIELDS[variant], key)
        for number, (page, output) in enumerate(
            zip(image.manifest.additional_pages, image.additional_pages, strict=True),
            start=2,
        ):
            _read_file(connection, access, file_id)
            await storage.put_private(
                access=access,
                key=evidence_key(
                    access=access,
                    bundle_id=row.evidence_bundle_id,
                    file_id=file_id,
                    variant="processing",
                    page_number=number,
                ),
                data=output,
                sha256=page.sha256,
                media_type="image/png",
            )
        await _verify_stored(storage, access, row, image.manifest)
        _publish(connection, access, row, image)
    await _retire_original(connection, storage, access, file_id)


def _run(
    engine: Engine, storage: EvidenceStorage, access: LedgerAccess, file_id: UUID
) -> None:
    with engine.connect() as connection:
        _read_file(connection, access, file_id)
        lock_id = cast(file_id.int & ((1 << 63) - 1), BigInteger)
        try:
            acquired = connection.scalar(select(func.pg_try_advisory_lock(lock_id)))
            connection.commit()
        except BaseException:
            connection.invalidate()
            raise
        if not acquired:
            raise EvidencePreprocessingBusy
        try:
            asyncio.run(_preprocess_locked(connection, storage, access, file_id))
        except Exception:
            logger.warning("evidence_preprocessing_failed file_id=%s", file_id)
            raise
        finally:
            try:
                connection.rollback()
                released = connection.scalar(select(func.pg_advisory_unlock(lock_id)))
                connection.commit()
                if not released:
                    raise EvidencePreprocessingError
            except BaseException:
                # A session lock must never escape into a pooled connection.
                connection.invalidate()
                raise


async def preprocess_evidence_file(
    *, engine: Engine, storage: EvidenceStorage, access: LedgerAccess, file_id: UUID
) -> None:
    """PEI-040 stage: cancellation stops waiting, not an in-flight file operation."""
    require_minimum_role(access=access, minimum_role="editor")
    await asyncio.to_thread(_run, engine, storage, access, file_id)


def mark_preprocessing_failed(
    *, engine: Engine, access: LedgerAccess, file_id: UUID, code: str, run_id: UUID
) -> None:
    """Serialize with completion and run changes; never poison a newer retry."""
    with (
        engine.connect() as connection,
        Session(connection) as session,
        session.begin(),
    ):
        row = _authorized_file(session, access, file_id)
        session.execute(
            select(
                func.pg_advisory_xact_lock(
                    cast(file_id.int & ((1 << 63) - 1), BigInteger)
                )
            )
        )
        session.expire_all()
        row = _authorized_file(session, access, file_id)
        bundle = lock_bundle(session, access, row.evidence_bundle_id)
        if bundle.processing_run_id != run_id or bundle.status != "preprocessing":
            return
        completed = row.original_storage_key is None and all(
            getattr(row, field) for field in _FIELDS.values()
        )
        if not completed and row.preprocessing_failure_code is None:
            row.preprocessing_failure_code = code
            row.updated_at = func.now()
