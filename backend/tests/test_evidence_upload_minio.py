import asyncio
from typing import cast
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_evidence_storage_minio import minio_settings
from test_evidence_upload_http_postgres import PNG, UploadSetup, upload_setup

from app.models import EvidenceFile
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

__all__ = ["minio_settings", "upload_setup"]


def test_upload_endpoint_real_private_minio_happy_path(
    upload_setup: UploadSetup,
    minio_settings: EvidenceStorageSettings,
) -> None:
    setup = upload_setup
    storage = asyncio.run(S3EvidenceStorage.open(minio_settings))
    cast(FastAPI, setup.client.app).state.evidence_storage = storage
    payloads = [PNG, PNG + b"second"]
    response = setup.post(payloads)
    assert response.status_code == 201, response.text
    with Session(setup.engine) as session:
        files = list(
            session.scalars(
                select(EvidenceFile)
                .where(
                    EvidenceFile.evidence_bundle_id == UUID(response.json()["id"]),
                    EvidenceFile.ledger_id == setup.access.ledger_id,
                )
                .order_by(EvidenceFile.file_order)
            )
        )
        assert len(files) == 2
        for file, original in zip(files, payloads, strict=True):
            assert file.original_storage_key is not None
            assert (
                asyncio.run(
                    storage.get(access=setup.access, key=file.original_storage_key)
                )
                == original
            )
    assert setup.rows() == (1, 2, 1)
