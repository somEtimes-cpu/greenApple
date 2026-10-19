"""HTTP viewer over real private MinIO, with generated PNG evidence only."""

import httpx
from test_evidence_storage_minio import minio_settings
from test_evidence_upload_http_postgres import PNG, UploadSetup, code, upload_setup
from test_evidence_viewer_http_postgres import get, process_upload, viewer_setup

from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings

__all__ = ["minio_settings", "upload_setup", "viewer_setup"]


def test_queued_stage_upload_and_authorized_stream_over_private_minio(
    viewer_setup: UploadSetup, minio_settings: EvidenceStorageSettings
) -> None:
    import asyncio

    setup = viewer_setup
    storage = asyncio.run(S3EvidenceStorage.open(minio_settings))
    setup.app.state.evidence_storage = storage
    receipt = setup.post([PNG, PNG + b"second"]).json()
    process_upload(setup, receipt)
    bundle_id = receipt["id"]
    detail = get(setup, f"bundles/{bundle_id}").json()
    assert [file["state"] for file in detail["files"]] == ["processed"] * 2
    for file in detail["files"]:
        file_id = file["id"]
        suffix = f"files/{file_id}/download?variant=archival"
        response = get(setup, suffix)
        assert response.status_code == 200 and response.content[:4] == b"RIFF"
        assert response.headers["cache-control"] == "no-store"
        code(get(setup, suffix, other=True), 404, "not_found")
        key = (
            f"ledgers/{setup.access.ledger_id}/evidence/{bundle_id}/archival/{file_id}"
        )
        with httpx.Client(trust_env=False, timeout=5) as client:
            anonymous = client.get(
                f"{minio_settings.endpoint_url}/{minio_settings.bucket}/{key}"
            )
        assert anonymous.status_code == 403
