"""Durable, idempotent cleanup of stored evidence after its rows are deleted.

Deletion queues every object key in the same transaction that deletes the rows;
after commit, ``purge_pending`` removes objects whose ledger or bundle is gone.
"""

import logging
from typing import cast
from uuid import UUID, uuid5

from fastapi import Request
from sqlalchemy import Engine, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.ledger import LedgerAccess
from app.evidence.preprocessing import MANIFEST_EVENTS
from app.models import (
    AuditEvent,
    EvidenceBundle,
    EvidenceDeletion,
    EvidenceFile,
    Ledger,
)
from app.storage import EvidenceStorage, EvidenceVariant, evidence_key

logger = logging.getLogger(__name__)


def queue_evidence_objects(
    session: Session,
    access: LedgerAccess,
    *,
    unavailable: type[Exception],
    bundle_id: UUID | None = None,
) -> None:
    """Queue the stored objects of the ledger's evidence, or of one bundle."""
    after: UUID | None = None
    while True:
        query = select(EvidenceFile).where(EvidenceFile.ledger_id == access.ledger_id)
        if bundle_id is not None:
            query = query.where(EvidenceFile.evidence_bundle_id == bundle_id)
        if after is not None:
            query = query.where(EvidenceFile.id > after)
        files = session.scalars(query.order_by(EvidenceFile.id).limit(100)).all()
        if not files:
            return
        # PDF pages after page one are recorded in each file's manifests: the first
        # processing run and, for files stored in the older layout, the conversion.
        manifests: dict[UUID, list[dict[str, object]]] = {}
        for resource_id, metadata in session.execute(
            select(AuditEvent.resource_id, AuditEvent.metadata_json).where(
                AuditEvent.ledger_id == access.ledger_id,
                AuditEvent.event_type.in_(MANIFEST_EVENTS),
                AuditEvent.id.in_(
                    [
                        uuid5(file.id, event)
                        for file in files
                        for event in MANIFEST_EVENTS
                    ]
                ),
            )
        ).tuples():
            if not isinstance(metadata, dict):
                raise unavailable
            manifests.setdefault(resource_id, []).append(metadata)
        rows: dict[str, UUID | None] = {}
        for file in files:
            owner = None if bundle_id is None else file.evidence_bundle_id
            for key in (
                file.original_storage_key,
                file.image_storage_key,
                file.preview_storage_key,
                file.archival_storage_key,
                file.processing_storage_key,
                file.thumbnail_storage_key,
            ):
                if key is not None:
                    rows[key] = owner
            for metadata in manifests.get(file.id, []):
                pages = metadata.get("additional_pages", [])
                if not isinstance(pages, list) or len(pages) > 19:
                    raise unavailable
                variant: EvidenceVariant = (
                    "image" if "image" in metadata else "processing"
                )
                # Older-layout pages exist only until the file's conversion retires them.
                if variant == "processing" and file.processing_storage_key is None:
                    continue
                for number in range(2, len(pages) + 2):
                    key = evidence_key(
                        access=access,
                        bundle_id=file.evidence_bundle_id,
                        file_id=file.id,
                        variant=variant,
                        page_number=number,
                    )
                    rows[key] = owner
        if rows:
            session.execute(
                insert(EvidenceDeletion)
                .values(
                    [
                        {
                            "key": key,
                            "ledger_id": access.ledger_id,
                            "evidence_bundle_id": rows[key],
                        }
                        for key in sorted(rows)
                    ]
                )
                .on_conflict_do_nothing(index_elements=[EvidenceDeletion.key])
            )
        after = files[-1].id
        for file in files:
            session.expunge(file)


async def purge_pending(
    *,
    engine: Engine,
    storage: EvidenceStorage | None,
    ledger_ids: list[UUID] | None = None,
    max_batches: int = 1,
) -> int:
    if storage is None:
        return 0
    removed = 0
    for _ in range(max_batches):

        def load() -> list[tuple[UUID, str]]:
            with Session(engine) as session:
                # Never remove objects that a live ledger or bundle may still use.
                query = select(EvidenceDeletion.ledger_id, EvidenceDeletion.key).where(
                    or_(
                        ~select(Ledger.id)
                        .where(Ledger.id == EvidenceDeletion.ledger_id)
                        .exists(),
                        EvidenceDeletion.evidence_bundle_id.is_not(None)
                        & ~select(EvidenceBundle.id)
                        .where(EvidenceBundle.id == EvidenceDeletion.evidence_bundle_id)
                        .exists(),
                    )
                )
                if ledger_ids is not None:
                    query = query.where(EvidenceDeletion.ledger_id.in_(ledger_ids))
                return list(
                    session.execute(
                        query.order_by(
                            EvidenceDeletion.attempts,
                            EvidenceDeletion.created_at,
                            EvidenceDeletion.key,
                        ).limit(100)
                    ).tuples()
                )

        rows = await run_in_threadpool(load)
        if not rows:
            break
        groups: dict[UUID, list[str]] = {}
        for ledger_id, key in rows:
            groups.setdefault(ledger_id, []).append(key)
        failed = False
        for ledger_id, keys in groups.items():
            try:
                await storage.delete_objects(ledger_id=ledger_id, keys=keys)
            except Exception:
                failed = True

                def record_failure() -> None:
                    with engine.begin() as connection:
                        connection.execute(
                            update(EvidenceDeletion)
                            .where(
                                EvidenceDeletion.key.in_(keys),
                                EvidenceDeletion.ledger_id == ledger_id,
                            )
                            .values(attempts=EvidenceDeletion.attempts + 1)
                        )

                await run_in_threadpool(record_failure)
                logger.warning(
                    '{"event":"evidence_deletion_retry","objects":%d}', len(keys)
                )
            else:

                def complete() -> None:
                    with engine.begin() as connection:
                        connection.execute(
                            delete(EvidenceDeletion).where(
                                EvidenceDeletion.key.in_(keys),
                                EvidenceDeletion.ledger_id == ledger_id,
                            )
                        )

                await run_in_threadpool(complete)
                removed += len(keys)
        if failed:
            break
    return removed


async def purge_after_commit(request: Request, ledger_ids: list[UUID]) -> None:
    """Best-effort purge once the deletion has committed; the queue retries later."""
    # Never tell clients the deletion rolled back because object storage failed.
    try:
        await purge_pending(
            engine=cast(Engine, request.app.state.provisioning_engine),
            storage=cast(EvidenceStorage | None, request.app.state.evidence_storage),
            ledger_ids=ledger_ids,
        )
    except Exception:
        logger.warning('{"event":"evidence_deletion_retry_unavailable"}')
