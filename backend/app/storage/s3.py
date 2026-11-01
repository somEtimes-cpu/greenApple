"""S3-compatible adapter. No SDK exception or private URL crosses this boundary."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, TypeVar
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.auth.ledger import LedgerAccess
from app.storage import (
    MAX_OBJECT_BYTES,
    EvidenceObjectNotFound,
    EvidenceStorageUnavailable,
    authorize_key,
    validate_ledger_key,
    validate_put,
    validate_ttl,
    verify_hash,
)
from app.storage.settings import EvidenceStorageSettings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import (
        HeadObjectOutputTypeDef,
        ListObjectsV2RequestTypeDef,
    )

_T = TypeVar("_T")


class S3EvidenceStorage:
    def __init__(
        self, *, client: "S3Client", settings: EvidenceStorageSettings
    ) -> None:
        self._client = client
        self._settings = settings

    @classmethod
    async def open(
        cls, settings: EvidenceStorageSettings, *, create_bucket: bool = True
    ) -> "S3EvidenceStorage":
        # SDK wire logs include signed URLs, credentials and response bodies.
        for name in ("boto3", "botocore", "urllib3", "s3transfer"):
            logging.getLogger(name).setLevel(logging.WARNING)
        client = boto3.client(
            "s3",
            endpoint_url=settings.endpoint_url,
            region_name=settings.region,
            aws_access_key_id=settings.access_key_id.get_secret_value(),
            aws_secret_access_key=settings.secret_access_key.get_secret_value(),
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=2,
                read_timeout=5,
                retries={"mode": "standard", "total_max_attempts": 2},
                proxies={},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        storage = cls(client=client, settings=settings)
        try:
            await storage._call(
                lambda: storage._initialize(create_bucket=create_bucket),
                check_privacy=False,
            )
        except BaseException:
            await storage.aclose()
            raise
        return storage

    def _initialize(self, *, create_bucket: bool = True) -> None:
        bucket = self._settings.bucket
        try:
            self._client.head_bucket(Bucket=bucket)
        except ClientError as error:
            if not create_bucket or error.response["Error"]["Code"] not in {
                "404",
                "NoSuchBucket",
            }:
                raise
            try:
                if self._settings.region == "us-east-1":
                    self._client.create_bucket(Bucket=bucket)
                else:
                    self._client.create_bucket(
                        Bucket=bucket,
                        CreateBucketConfiguration={
                            "LocationConstraint": self._settings.region,  # type: ignore[typeddict-item]
                        },
                    )
            except ClientError as create_error:
                if create_error.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                    raise
        self._assert_private()

    def _assert_private(self) -> None:
        try:
            self._client.get_bucket_policy(Bucket=self._settings.bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] != "NoSuchBucketPolicy":
                raise
        else:
            raise EvidenceStorageUnavailable
        acl = self._client.get_bucket_acl(Bucket=self._settings.bucket)
        if any(g["Grantee"].get("Type") == "Group" for g in acl.get("Grants", [])):
            raise EvidenceStorageUnavailable

    async def _call(
        self, operation: Callable[[], _T], *, check_privacy: bool = True
    ) -> _T:
        def execute() -> _T:
            try:
                if check_privacy:
                    self._assert_private()
                return operation()
            except (BotoCoreError, ClientError, OSError):
                raise EvidenceStorageUnavailable from None

        return await asyncio.to_thread(execute)

    def _head(self, key: str) -> "HeadObjectOutputTypeDef":
        try:
            result = self._client.head_object(Bucket=self._settings.bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
                raise EvidenceObjectNotFound from None
            raise
        self._assert_object_private(key)
        return result

    def _assert_object_private(self, key: str) -> None:
        try:
            acl = self._client.get_object_acl(Bucket=self._settings.bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] == "NoSuchKey":
                raise EvidenceObjectNotFound from None
            raise
        if any(g["Grantee"].get("Type") == "Group" for g in acl.get("Grants", [])):
            raise EvidenceStorageUnavailable

    async def put_private(
        self,
        *,
        access: LedgerAccess,
        key: str,
        data: bytes,
        sha256: str,
        media_type: str,
    ) -> None:
        authorize_key(access=access, key=key, write=True)
        validate_put(data=data, sha256=sha256, media_type=media_type)
        await self._call(
            lambda: self._client.put_object(
                Bucket=self._settings.bucket,
                Key=key,
                Body=data,
                ContentType=media_type,
                ContentDisposition="attachment",
                Metadata={"sha256": sha256},
            )
        )

    async def get(self, *, access: LedgerAccess, key: str) -> bytes:
        authorize_key(access=access, key=key)

        def download() -> bytes:
            self._assert_object_private(key)
            try:
                result = self._client.get_object(Bucket=self._settings.bucket, Key=key)
            except ClientError as error:
                if error.response["Error"]["Code"] == "NoSuchKey":
                    raise EvidenceObjectNotFound from None
                raise
            body = result["Body"]
            try:
                length = result["ContentLength"]
                if not 0 <= length <= MAX_OBJECT_BYTES:
                    raise EvidenceStorageUnavailable
                data = body.read(MAX_OBJECT_BYTES + 1)
                if len(data) != length:
                    raise EvidenceStorageUnavailable
                verify_hash(data, result.get("Metadata", {}).get("sha256", ""))
                return data
            finally:
                body.close()

        return await self._call(download)

    async def exists(self, *, access: LedgerAccess, key: str) -> bool:
        authorize_key(access=access, key=key)
        try:
            await self._call(lambda: self._head(key))
        except EvidenceObjectNotFound:
            return False
        return True

    async def delete(self, *, access: LedgerAccess, key: str) -> None:
        authorize_key(access=access, key=key, write=True)
        await self._call(
            lambda: self._client.delete_object(Bucket=self._settings.bucket, Key=key)
        )

    async def delete_objects(self, *, ledger_id: UUID, keys: Sequence[str]) -> None:
        if len(keys) > 1000:
            raise ValueError("Deletion batch exceeds limit")
        for key in keys:
            validate_ledger_key(ledger_id=ledger_id, key=key)
        if not keys:
            return
        result = await self._call(
            lambda: self._client.delete_objects(
                Bucket=self._settings.bucket,
                Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True},
            )
        )
        if result.get("Errors"):
            raise EvidenceStorageUnavailable

    async def list_objects(
        self, *, cursor: str | None = None
    ) -> tuple[list[str], str | None]:
        def page() -> tuple[list[str], str | None]:
            arguments: ListObjectsV2RequestTypeDef = {
                "Bucket": self._settings.bucket,
                "Prefix": "ledgers/",
                "MaxKeys": 1000,
            }
            if cursor is not None:
                arguments["ContinuationToken"] = cursor
            result = self._client.list_objects_v2(**arguments)
            return [item["Key"] for item in result.get("Contents", [])], result.get(
                "NextContinuationToken"
            )

        return await self._call(page)

    async def create_download_url(
        self,
        *,
        access: LedgerAccess,
        key: str,
        expires_seconds: int | None = None,
    ) -> str:
        authorize_key(access=access, key=key)
        ttl = validate_ttl(
            self._settings.download_ttl_seconds
            if expires_seconds is None
            else expires_seconds
        )

        def sign() -> str:
            self._head(key)
            return self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._settings.bucket,
                    "Key": key,
                    "ResponseContentDisposition": "attachment",
                },
                ExpiresIn=ttl,
            )

        return await self._call(sign)

    async def aclose(self) -> None:
        await asyncio.to_thread(self._client.close)
