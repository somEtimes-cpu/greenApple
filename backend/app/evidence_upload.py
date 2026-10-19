"""Compensate private object writes until metadata/audit commit is acknowledged."""

import asyncio
import logging
from collections.abc import Awaitable
from uuid import uuid4

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.evidence_contracts import (
    EvidenceCommitUnknown,
    EvidenceUploadMetadata,
    PreparedEvidenceFile,
    StoredEvidenceFile,
    UploadedEvidenceBundle,
    UploadedEvidenceFile,
)
from app.evidence_service import persist_uploaded_bundle
from app.storage import EvidenceStorage, EvidenceStorageUnavailable, evidence_key

logger = logging.getLogger(__name__)


async def _settle[T](operation: Awaitable[T]) -> T:
    """Wait for IO threads even when cancelled, so compensation cannot race a put."""
    task = asyncio.ensure_future(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if task.done() and not task.cancelled():
            task.exception()
        raise


async def upload_evidence_bundle(
    *,
    engine: Engine,
    storage: EvidenceStorage,
    access: LedgerAccess,
    metadata: EvidenceUploadMetadata,
    files: list[PreparedEvidenceFile],
) -> UploadedEvidenceBundle:
    require_minimum_role(access=access, minimum_role="editor")
    bundle_id = uuid4()
    attempted: list[str] = []
    stored: list[StoredEvidenceFile] = []
    committed = False
    uncertain = False

    async def cleanup() -> None:
        failed = False
        for key in attempted:
            try:
                await storage.delete(access=access, key=key)
            except Exception:
                failed = True
        if failed:
            logger.error("evidence_upload_cleanup_failed bundle_id=%s", bundle_id)
            raise EvidenceStorageUnavailable

    def persist() -> UploadedEvidenceBundle:
        nonlocal committed, uncertain
        with Session(engine) as session:
            try:
                result = persist_uploaded_bundle(
                    session=session,
                    access=access,
                    bundle_id=bundle_id,
                    metadata=metadata,
                    files=stored,
                )
            except EvidenceCommitUnknown:
                # Session.close can itself fail and replace the commit exception.
                uncertain = True
                logger.error("evidence_upload_commit_unknown bundle_id=%s", bundle_id)
                raise
            committed = True
            return result

    try:
        for order, file in enumerate(files):
            file_id = uuid4()
            key = evidence_key(
                access=access, bundle_id=bundle_id, file_id=file_id, variant="original"
            )
            attempted.append(key)
            await file.upload.seek(0)
            data = await file.upload.read()
            await _settle(
                storage.put_private(
                    access=access,
                    key=key,
                    data=data,
                    sha256=file.sha256,
                    media_type=file.media_type,
                )
            )
            stored.append(
                StoredEvidenceFile(
                    detail=UploadedEvidenceFile(
                        id=file_id,
                        file_order=order,
                        media_type=file.media_type,
                        sha256=file.sha256,
                        byte_size_original=file.byte_size,
                    ),
                    original_filename=file.upload.filename,
                    key=key,
                )
            )
            del data
        return await _settle(asyncio.to_thread(persist))
    finally:
        if not committed and not uncertain:
            await _settle(cleanup())
