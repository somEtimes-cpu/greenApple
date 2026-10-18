"""Disposable Docker MinIO proof; only synthetic bytes and random credentials."""

import asyncio
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import boto3
import httpx
import pytest
from pydantic import SecretStr
from test_evidence_storage import DATA, DIGEST, KEY, OWNER

from app.storage import EvidenceHashMismatch, EvidenceObjectNotFound
from app.storage.s3 import S3EvidenceStorage
from app.storage.settings import EvidenceStorageSettings


@pytest.fixture
def minio_settings() -> Iterator[EvidenceStorageSettings]:
    image = "pei-004-minio:latest"
    try:
        for args in (["docker", "info"], ["docker", "image", "inspect", image]):
            subprocess.run(args, check=True, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Docker/MinIO unavailable; build scripts/minio as pei-004-minio")
    name = "pei-031-minio-" + uuid4().hex
    access_key, secret_key = secrets.token_hex(16), secrets.token_hex(24)
    environment = {
        **os.environ,
        "MINIO_ROOT_USER": access_key,
        "MINIO_ROOT_PASSWORD": secret_key,
    }
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--detach",
                "--pull",
                "never",
                "--name",
                name,
                "--publish",
                "127.0.0.1::9000",
                "--env",
                "MINIO_ROOT_USER",
                "--env",
                "MINIO_ROOT_PASSWORD",
                image,
                "server",
                "/data",
            ],
            env=environment,
            check=True,
            capture_output=True,
            timeout=15,
        )
        binding = subprocess.check_output(
            ["docker", "port", name, "9000/tcp"], text=True, timeout=10
        ).strip()
        endpoint = "http://" + binding
        with httpx.Client(trust_env=False, timeout=2) as client:
            deadline = time.monotonic() + 30
            while True:
                try:
                    if client.get(endpoint + "/minio/health/live").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    pytest.fail("Disposable MinIO did not become healthy")
                time.sleep(0.2)
        yield EvidenceStorageSettings(
            endpoint_url=endpoint,
            bucket="pei-031-" + uuid4().hex,
            access_key_id=SecretStr(access_key),
            secret_access_key=SecretStr(secret_key),
        )
    finally:
        subprocess.run(
            ["docker", "rm", "--force", name], capture_output=True, timeout=15
        )


def test_real_minio_private_evidence_contract(
    minio_settings: EvidenceStorageSettings,
) -> None:
    async def scenario() -> None:
        storage = await S3EvidenceStorage.open(minio_settings)
        try:
            assert not await storage.exists(access=OWNER, key=KEY)
            await storage.put_private(
                access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
            )
            assert await storage.get(access=OWNER, key=KEY) == DATA
            assert await storage.exists(access=OWNER, key=KEY)
            with pytest.raises(EvidenceHashMismatch):
                await storage.put_private(
                    access=OWNER,
                    key=KEY,
                    data=b"wrong",
                    sha256=DIGEST,
                    media_type="image/png",
                )
            assert await storage.get(access=OWNER, key=KEY) == DATA
            foreign = OWNER.model_copy(update={"ledger_id": UUID(int=99)})
            for operation in (
                storage.get(access=foreign, key=KEY),
                storage.exists(access=foreign, key=KEY),
                storage.delete(access=foreign, key=KEY),
                storage.create_download_url(access=foreign, key=KEY),
                storage.put_private(
                    access=foreign,
                    key=KEY,
                    data=DATA,
                    sha256=DIGEST,
                    media_type="image/png",
                ),
            ):
                with pytest.raises(EvidenceObjectNotFound):
                    await operation
            for ttl in (0, 301):
                with pytest.raises(ValueError):
                    await storage.create_download_url(
                        access=OWNER, key=KEY, expires_seconds=ttl
                    )
            default_url = await storage.create_download_url(access=OWNER, key=KEY)
            assert parse_qs(urlsplit(default_url).query)["X-Amz-Expires"] == ["300"]
            expiring_url = await storage.create_download_url(
                access=OWNER, key=KEY, expires_seconds=1
            )
            with httpx.Client(trust_env=False, timeout=5) as client:
                anonymous = client.get(
                    f"{minio_settings.endpoint_url}/{minio_settings.bucket}/{KEY}"
                )
                assert anonymous.status_code == 403
                signed = client.get(default_url)
                assert signed.status_code == 200 and signed.content == DATA
                assert signed.headers["content-disposition"] == "attachment"
                assert client.get(expiring_url).status_code == 200
                await asyncio.sleep(2.1)
                assert client.get(expiring_url).status_code == 403
            # Simulate stored corruption outside the adapter's validated put.
            raw = boto3.client(
                "s3",
                endpoint_url=minio_settings.endpoint_url,
                region_name="us-east-1",
                aws_access_key_id=minio_settings.access_key_id.get_secret_value(),
                aws_secret_access_key=minio_settings.secret_access_key.get_secret_value(),
            )
            try:
                raw.put_object(
                    Bucket=minio_settings.bucket,
                    Key=KEY,
                    Body=b"corrupt",
                    Metadata={"sha256": DIGEST},
                )
            finally:
                raw.close()
            with pytest.raises(EvidenceHashMismatch):
                await storage.get(access=OWNER, key=KEY)
            await storage.delete(access=OWNER, key=KEY)
            await storage.delete(access=OWNER, key=KEY)
            assert not await storage.exists(access=OWNER, key=KEY)
            with pytest.raises(EvidenceObjectNotFound):
                await storage.get(access=OWNER, key=KEY)
        finally:
            await storage.aclose()

    asyncio.run(scenario())
