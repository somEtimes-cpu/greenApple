#!/usr/bin/env python3
"""Run with the backend environment; --dry-run is the default. Counts only."""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import func, select  # noqa: E402

from app.evidence.cleanup import purge_pending  # noqa: E402
from app.accounts.reconciliation import reconcile_orphans  # noqa: E402
from app.models import EvidenceDeletion  # noqa: E402
from app.provisioning.settings import ProvisioningSettings, make_engine  # noqa: E402
from app.storage.s3 import S3EvidenceStorage  # noqa: E402
from app.storage.settings import EvidenceStorageSettings  # noqa: E402


async def run(*, dry_run: bool) -> dict[str, int]:
    engine = make_engine(ProvisioningSettings.from_environment())
    try:
        storage = await S3EvidenceStorage.open(
            EvidenceStorageSettings.from_environment(), create_bucket=False
        )
        try:
            # Durable rows are cleared only after their storage delete succeeds.
            retried = 0
            if not dry_run:
                while removed := await purge_pending(engine=engine, storage=storage):
                    retried += removed
            counts = await reconcile_orphans(
                engine=engine, storage=storage, dry_run=dry_run
            )
            with engine.connect() as connection:
                pending = connection.scalar(
                    select(func.count()).select_from(EvidenceDeletion)
                )
            return {"retried": retried, "pending": pending or 0, **counts}
        finally:
            await storage.aclose()
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="List counts without deletion (default)"
    )
    mode.add_argument(
        "--delete",
        action="store_true",
        help="Purge absent-ledger objects and retry committed deletions",
    )
    args = parser.parse_args()
    # Database/storage SDK exceptions can contain private keys and connection data.
    logging.disable(logging.CRITICAL)
    try:
        counts = asyncio.run(run(dry_run=not args.delete))
    except Exception:
        print(json.dumps({"error": "purge_unavailable"}))
        return 1
    print(json.dumps(counts, sort_keys=True))
    return (
        1
        if counts["failed"] or counts["invalid"] or (args.delete and counts["pending"])
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
