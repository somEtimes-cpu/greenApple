"""Convert receipt images stored in the older three-copy layout; safe to rerun.

`make prod-up` runs this after every deploy. A file keeps its older copies until
its JPEG copies are stored and verified, so an interrupted or failed conversion is
simply retried by the next run. Logs carry file ids and error types only.
"""

import asyncio
import logging
import sys
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.evidence.preprocessing_service import preprocess_evidence_file
from app.jobs.evidence import load_editor_access
from app.models import EvidenceFile
from app.provisioning.settings import ProvisioningSettings, make_engine
from app.storage import EvidenceStorage
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

logger = logging.getLogger(__name__)


def _unconverted(engine: Engine) -> list[tuple[UUID, UUID, UUID]]:
    with Session(engine) as session:
        return list(
            session.execute(
                select(
                    EvidenceFile.ledger_id,
                    EvidenceFile.evidence_bundle_id,
                    EvidenceFile.id,
                )
                .where(
                    EvidenceFile.image_storage_key.is_(None),
                    EvidenceFile.processing_storage_key.is_not(None),
                    EvidenceFile.original_storage_key.is_(None),
                    EvidenceFile.preprocessing_failure_code.is_(None),
                )
                .order_by(EvidenceFile.id)
            ).tuples()
        )


async def convert_stored_images(
    engine: Engine, storage: EvidenceStorage
) -> tuple[int, int]:
    """Return (converted, failed); each file is converted under its own lock."""
    converted = failed = 0
    for ledger_id, bundle_id, file_id in _unconverted(engine):
        # The conversion is recorded as an action of a current owner or editor.
        access = load_editor_access(engine, ledger_id, bundle_id)
        try:
            if access is None:
                raise LookupError
            await preprocess_evidence_file(
                engine=engine, storage=storage, access=access, file_id=file_id
            )
            converted += 1
        except Exception as error:
            failed += 1
            logger.warning(
                '{"event":"evidence_conversion_failed","file_id":"%s","error":"%s"}',
                file_id,
                type(error).__qualname__,
            )
    return converted, failed


async def _main() -> tuple[int, int]:
    engine = make_engine(ProvisioningSettings.from_environment())
    try:
        storage = await S3EvidenceStorage.open(
            EvidenceStorageSettings.from_environment()
        )
        try:
            return await convert_stored_images(engine, storage)
        finally:
            await storage.aclose()
    finally:
        engine.dispose()


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    converted, failed = asyncio.run(_main())
    print(f"Receipt images converted: {converted}; failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
