import asyncio
import io
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from mypy_boto3_s3 import S3Client
from test_evidence_storage import DATA, DIGEST, KEY, OWNER
from test_evidence_storage_settings import settings

from app.storage import (
    EvidenceHashMismatch,
    EvidenceObjectNotFound,
    EvidenceStorageUnavailable,
)
from app.storage.s3 import S3EvidenceStorage


@contextmanager
def stub_storage() -> Iterator[tuple[S3EvidenceStorage, Stubber]]:
    client: S3Client = boto3.client(
        "s3",
        endpoint_url="http://127.0.0.1:9000",
        region_name="us-east-1",
        aws_access_key_id="synthetic",
        aws_secret_access_key="synthetic",
    )
    with Stubber(client) as stub:
        yield S3EvidenceStorage(client=client, settings=settings()), stub
        stub.assert_no_pending_responses()
    client.close()


def private_bucket(stub: Stubber) -> None:
    stub.add_client_error(
        "get_bucket_policy",
        "NoSuchBucketPolicy",
        expected_params={"Bucket": "greenapple-evidence"},
    )
    stub.add_response(
        "get_bucket_acl",
        {
            "Owner": {"ID": "owner"},
            "Grants": [
                {
                    "Grantee": {"Type": "CanonicalUser", "ID": "owner"},
                    "Permission": "FULL_CONTROL",
                }
            ],
        },
        {"Bucket": "greenapple-evidence"},
    )


@pytest.mark.parametrize("operation", ["get", "exists", "sign"])
def test_public_object_acl_fails_closed_even_in_private_bucket(operation: str) -> None:
    with stub_storage() as (storage, stub):
        private_bucket(stub)
        if operation != "get":
            stub.add_response("head_object", {})
        stub.add_response(
            "get_object_acl",
            {
                "Grants": [
                    {
                        "Grantee": {
                            "Type": "Group",
                            "URI": "http://acs.amazonaws.com/groups/global/AllUsers",
                        },
                        "Permission": "READ",
                    }
                ]
            },
        )
        with pytest.raises(EvidenceStorageUnavailable):
            if operation == "get":
                asyncio.run(storage.get(access=OWNER, key=KEY))
            elif operation == "exists":
                asyncio.run(storage.exists(access=OWNER, key=KEY))
            else:
                asyncio.run(storage.create_download_url(access=OWNER, key=KEY))


def test_foreign_key_rejected_before_any_s3_request() -> None:
    with stub_storage() as (storage, _):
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
                asyncio.run(operation)


@pytest.mark.parametrize("public_mode", ["policy", "acl"])
def test_public_bucket_fails_closed(public_mode: str) -> None:
    with stub_storage() as (storage, stub):
        if public_mode == "policy":
            stub.add_response("get_bucket_policy", {"Policy": "{}"})
        else:
            stub.add_client_error("get_bucket_policy", "NoSuchBucketPolicy")
            stub.add_response(
                "get_bucket_acl",
                {
                    "Grants": [
                        {
                            "Grantee": {
                                "Type": "Group",
                                "URI": "http://acs.amazonaws.com/groups/global/AllUsers",
                            },
                            "Permission": "READ",
                        }
                    ]
                },
            )
        with pytest.raises(EvidenceStorageUnavailable):
            asyncio.run(storage.create_download_url(access=OWNER, key=KEY))


@pytest.mark.parametrize("mode", ["missing", "denied", "outage"])
def test_only_missing_objects_mean_absent(mode: str) -> None:
    with stub_storage() as (storage, stub):
        private_bucket(stub)
        code = {"missing": "404", "denied": "AccessDenied", "outage": "InternalError"}[
            mode
        ]
        stub.add_client_error("head_object", code, "private-sentinel")
        if mode == "missing":
            assert not asyncio.run(storage.exists(access=OWNER, key=KEY))
        else:
            with pytest.raises(EvidenceStorageUnavailable) as error:
                asyncio.run(storage.exists(access=OWNER, key=KEY))
            assert "private-sentinel" not in str(error.value)


@pytest.mark.parametrize(
    "mode", ["valid", "corrupt", "missing_hash", "oversize", "short"]
)
def test_download_verifies_hash_and_closes_stream(mode: str) -> None:
    with stub_storage() as (storage, stub):
        private_bucket(stub)
        stub.add_response("get_object_acl", {"Grants": []})
        stream = io.BytesIO(DATA)
        length = 20 * 1024 * 1024 + 1 if mode == "oversize" else len(DATA)
        stub.add_response(
            "get_object",
            {
                "Body": StreamingBody(stream, len(DATA)),
                "ContentLength": length,
                "Metadata": {}
                if mode == "missing_hash"
                else {"sha256": "0" * 64 if mode == "corrupt" else DIGEST},
            },
        )
        if mode == "short":
            stream.truncate(1)
        if mode == "valid":
            assert asyncio.run(storage.get(access=OWNER, key=KEY)) == DATA
        else:
            with pytest.raises((EvidenceHashMismatch, EvidenceStorageUnavailable)):
                asyncio.run(storage.get(access=OWNER, key=KEY))
        assert stream.closed


def test_put_supplies_verified_hash_and_attachment() -> None:
    with stub_storage() as (storage, stub):
        private_bucket(stub)
        stub.add_response(
            "put_object",
            {},
            {
                "Bucket": "greenapple-evidence",
                "Key": KEY,
                "Body": DATA,
                "ContentType": "image/png",
                "Metadata": {"sha256": DIGEST},
                "ContentDisposition": "attachment",
            },
        )
        asyncio.run(
            storage.put_private(
                access=OWNER, key=KEY, data=DATA, sha256=DIGEST, media_type="image/png"
            )
        )
