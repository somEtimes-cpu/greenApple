"""Upload → verified derivatives → retired original with actual private MinIO."""

import asyncio
from io import BytesIO

import pytest
from PIL import Image
from test_evidence_preprocessing import synthetic_image
from test_evidence_preprocessing_postgres import file_row, uploaded
from test_evidence_storage_minio import minio_settings
from test_evidence_upload_http_postgres import UploadSetup, upload_setup

from app.evidence.preprocessing_service import preprocess_evidence_file
from app.storage import EvidenceObjectNotFound
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

__all__ = ["minio_settings", "upload_setup"]


def test_real_minio_preprocess_verified_derivatives(
    upload_setup: UploadSetup, minio_settings: EvidenceStorageSettings
) -> None:
    setup = upload_setup
    storage = asyncio.run(S3EvidenceStorage.open(minio_settings))
    setup.app.state.evidence_storage = storage
    try:
        original, icc = synthetic_image(orientation=8)
        row = uploaded(setup, original)
        assert row.original_storage_key is not None
        original_key = row.original_storage_key

        async def scenario() -> None:
            assert await storage.get(access=setup.access, key=original_key) == original
            for _ in range(2):
                await preprocess_evidence_file(
                    engine=setup.engine,
                    storage=storage,
                    access=setup.access,
                    file_id=row.id,
                )
            result = file_row(setup, row.id)
            assert result.original_storage_key is None
            assert not await storage.exists(access=setup.access, key=original_key)
            for key in (
                result.archival_storage_key,
                result.processing_storage_key,
                result.thumbnail_storage_key,
            ):
                assert key is not None
                data = await storage.get(access=setup.access, key=key)
                with Image.open(BytesIO(data)) as image:
                    image.load()
                    assert image.size == (40, 80) and not image.getexif()
                    assert image.info["icc_profile"] == icc
                with pytest.raises(EvidenceObjectNotFound):
                    await storage.get(access=setup.other, key=key)

        asyncio.run(scenario())
    finally:
        asyncio.run(storage.aclose())
