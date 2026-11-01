"""Idempotent, bounded cleanup of objects after committed ledger deletion."""

import logging
from uuid import UUID

from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.models import EvidenceDeletion, Ledger
from app.storage import EvidenceStorage

logger = logging.getLogger(__name__)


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
                query = select(EvidenceDeletion.ledger_id, EvidenceDeletion.key).where(
                    ~select(Ledger.id)
                    .where(Ledger.id == EvidenceDeletion.ledger_id)
                    .exists()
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
