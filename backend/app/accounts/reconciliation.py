"""Scan private evidence in bounded pages; never emit object keys or ledger IDs."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import Engine, select
from starlette.concurrency import run_in_threadpool

from app.models import Ledger
from app.storage import EvidenceObjectNotFound, EvidenceStorage, validate_ledger_key


async def reconcile_orphans(
    *,
    engine: Engine,
    storage: EvidenceStorage,
    dry_run: bool,
) -> dict[str, int]:
    counts = {"scanned": 0, "orphaned": 0, "deleted": 0, "failed": 0, "invalid": 0}
    cursor: str | None = None
    while True:
        keys, next_cursor = await storage.list_objects(cursor=cursor)
        groups: dict[UUID, list[str]] = defaultdict(list)
        for key in keys:
            counts["scanned"] += 1
            try:
                ledger_id = UUID(key.split("/")[1])
                validate_ledger_key(ledger_id=ledger_id, key=key)
            except (ValueError, IndexError, EvidenceObjectNotFound):
                counts["invalid"] += 1
                continue
            groups[ledger_id].append(key)

        def existing_ledgers() -> set[UUID]:
            with engine.connect() as connection:
                return set(
                    connection.scalars(select(Ledger.id).where(Ledger.id.in_(groups)))
                )

        existing = await run_in_threadpool(existing_ledgers)
        for ledger_id, orphan_keys in groups.items():
            if ledger_id in existing:
                continue
            counts["orphaned"] += len(orphan_keys)
            if not dry_run:
                try:
                    await storage.delete_objects(ledger_id=ledger_id, keys=orphan_keys)
                except Exception:
                    counts["failed"] += len(orphan_keys)
                else:
                    counts["deleted"] += len(orphan_keys)
        if next_cursor is None:
            return counts
        if next_cursor == cursor:
            raise RuntimeError("Evidence listing did not advance")
        cursor = next_cursor
