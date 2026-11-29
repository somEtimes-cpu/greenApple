"""Publish verified private copies before retiring the files they came from.

A file's source is its uploaded original or, for files stored before the single-copy
layout, its older lossless processing copy. Either way the stored result is one JPEG
per page plus a JPEG preview, and the source objects are deleted only afterwards.
"""

import asyncio
import logging
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import BigInteger, Connection, Engine, cast, func, select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.evidence.media_worker import ImageVariant
from app.evidence.preprocessing import (
    CONVERTED,
    PREPROCESSED,
    EvidencePreprocessingError,
    ImageManifest,
    LegacyManifest,
    ProcessedImage,
    ProcessingPageInfo,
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
    "image": "image_storage_key",
    "preview": "preview_storage_key",
}
_SOURCE_FIELDS: dict[EvidenceVariant, str] = {
    "original": "original_storage_key",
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
    fields: list[tuple[EvidenceVariant, str]] = [
        *_FIELDS.items(),
        *_SOURCE_FIELDS.items(),
    ]
    for variant, field in fields:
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


def _metadata(
    session: Session, access: LedgerAccess, file_id: UUID, event: str
) -> dict[str, Any] | None:
    return session.scalar(
        select(AuditEvent.metadata_json).where(
            # Indexed lookup and uniqueness without scanning a ledger's history.
            AuditEvent.id == uuid5(file_id, event),
            AuditEvent.ledger_id == access.ledger_id,
            AuditEvent.resource_type == "evidence_file",
            AuditEvent.resource_id == file_id,
            AuditEvent.event_type == event,
        )
    )


def load_image_manifest(
    session: Session, access: LedgerAccess, file_id: UUID
) -> ImageManifest:
    """The manifest of a file's stored JPEG copies, converted or first-processed."""
    for event in (CONVERTED, PREPROCESSED):
        metadata = _metadata(session, access, file_id, event)
        if metadata is not None and "image" in metadata:
            return ImageManifest.model_validate(metadata)
    raise EvidencePreprocessingError


def _legacy_manifest(
    session: Session, access: LedgerAccess, file_id: UUID
) -> LegacyManifest:
    metadata = _metadata(session, access, file_id, PREPROCESSED)
    if metadata is None:
        raise EvidencePreprocessingError
    return LegacyManifest.model_validate(metadata)


def _page_key(
    access: LedgerAccess, row: EvidenceFile, variant: EvidenceVariant, number: int
) -> str:
    return evidence_key(
        access=access,
        bundle_id=row.evidence_bundle_id,
        file_id=row.id,
        variant=variant,
        page_number=number,
    )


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
        data = await storage.get(
            access=access, key=_page_key(access, row, "image", number)
        )
        if len(data) != page.byte_size:
            raise EvidencePreprocessingError
        verify_hash(data, page.sha256)


async def _derive(
    connection: Connection,
    storage: EvidenceStorage,
    access: LedgerAccess,
    row: EvidenceFile,
) -> tuple[ProcessedImage, str]:
    """Build the JPEG copies from the original, or from an older lossless copy."""
    if row.original_storage_key is not None:
        data = await storage.get(access=access, key=row.original_storage_key)
        if len(data) != row.byte_size_original or len(data) > MAX_OBJECT_BYTES:
            raise EvidencePreprocessingError
        verify_hash(data, row.sha256)
        return generate_image_derivatives(data=data, media_type=row.media_type), (
            PREPROCESSED
        )
    if row.processing_storage_key is None:
        raise EvidencePreprocessingError
    with Session(connection, expire_on_commit=False) as session, session.begin():
        _authorized_file(session, access, row.id)
        legacy = _legacy_manifest(session, access, row.id)
    pages: list[ProcessedImage] = []
    for number, info in enumerate([legacy.processing, *legacy.additional_pages], 1):
        data = await storage.get(
            access=access, key=_page_key(access, row, "processing", number)
        )
        if not data or len(data) > MAX_OBJECT_BYTES:
            raise EvidencePreprocessingError
        verify_hash(data, info.sha256)
        pages.append(generate_image_derivatives(data=data, media_type="image/png"))
    first, rest = pages[0], pages[1:]
    manifest = ImageManifest(
        source_width=legacy.source_width,
        source_height=legacy.source_height,
        image=first.manifest.image,
        preview=first.manifest.preview,
        additional_pages=[
            ProcessingPageInfo(
                **page.manifest.image.model_dump(),
                byte_size=len(page.derivatives["image"]),
            )
            for page in rest
        ],
    )
    converted = ProcessedImage(
        manifest=manifest,
        derivatives=first.derivatives,
        additional_pages=[page.derivatives["image"] for page in rest],
    )
    return converted, CONVERTED


def _publish(
    connection: Connection,
    access: LedgerAccess,
    row: EvidenceFile,
    image: ProcessedImage,
    event: str,
) -> None:
    with Session(connection) as session, session.begin():
        current = _authorized_file(session, access, row.id)
        if (
            current.sha256 != row.sha256
            or current.original_storage_key != row.original_storage_key
            or current.processing_storage_key != row.processing_storage_key
        ):
            raise EvidencePreprocessingError
        for variant, field in _FIELDS.items():
            setattr(current, field, getattr(row, field))
        current.source_width = image.manifest.source_width
        current.source_height = image.manifest.source_height
        current.byte_size_image = len(image.derivatives["image"])
        current.updated_at = func.now()
        session.add(
            AuditEvent(
                id=uuid5(row.id, event),
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                resource_type="evidence_file",
                resource_id=row.id,
                event_type=event,
                metadata_json=image.manifest.model_dump(),
            )
        )
    # Any failure, including a lost commit acknowledgement, exits before deletion.


async def _retire_sources(
    connection: Connection,
    storage: EvidenceStorage,
    access: LedgerAccess,
    file_id: UUID,
) -> None:
    """Delete the original or older copies once the JPEG copies are verified."""
    with Session(connection, expire_on_commit=False) as session, session.begin():
        row = _authorized_file(session, access, file_id)
        if not any(getattr(row, field) for field in _SOURCE_FIELDS.values()):
            return
        manifest = load_image_manifest(session, access, file_id)
        legacy_pages = (
            len(_legacy_manifest(session, access, file_id).additional_pages)
            if row.processing_storage_key is not None
            else 0
        )
    await _verify_stored(storage, access, row, manifest)
    # Only this bounded delete/absence check holds membership against revocation.
    with Session(connection) as session, session.begin():
        current = _authorized_file(session, access, file_id)
        keys = [
            key
            for field in _SOURCE_FIELDS.values()
            if (key := getattr(current, field)) is not None
        ]
        if current.processing_storage_key is not None:
            keys += [
                _page_key(access, current, "processing", number)
                for number in range(2, legacy_pages + 2)
            ]
        for key in keys:
            await storage.delete(access=access, key=key)
            if await storage.exists(access=access, key=key):
                raise EvidenceStorageUnavailable
        if current.original_storage_key is not None:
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
        for field in _SOURCE_FIELDS.values():
            setattr(current, field, None)
        current.byte_size_archival = current.byte_size_processing = None
        current.updated_at = func.now()


async def _preprocess_locked(
    connection: Connection,
    storage: EvidenceStorage,
    access: LedgerAccess,
    file_id: UUID,
) -> None:
    row = _read_file(connection, access, file_id)
    if row.preprocessing_failure_code is not None:
        return
    if row.image_storage_key is None:
        image, event = await _derive(connection, storage, access, row)
        _read_file(connection, access, file_id)
        for variant, output in image.derivatives.items():
            key = _page_key(access, row, variant, 1)
            await storage.put_private(
                access=access,
                key=key,
                data=output,
                sha256=image.manifest.derivative(variant).sha256,
                media_type="image/jpeg",
            )
            setattr(row, _FIELDS[variant], key)
        for number, (page, output) in enumerate(
            zip(image.manifest.additional_pages, image.additional_pages, strict=True),
            start=2,
        ):
            _read_file(connection, access, file_id)
            await storage.put_private(
                access=access,
                key=_page_key(access, row, "image", number),
                data=output,
                sha256=page.sha256,
                media_type="image/jpeg",
            )
        await _verify_stored(storage, access, row, image.manifest)
        _publish(connection, access, row, image, event)
    await _retire_sources(connection, storage, access, file_id)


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
        completed = (
            row.original_storage_key is None and row.image_storage_key is not None
        )
        if not completed and row.preprocessing_failure_code is None:
            row.preprocessing_failure_code = code
            row.updated_at = func.now()
