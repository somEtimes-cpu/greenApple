import os
import re
from typing import Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class EvidenceStorageSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )
    endpoint_url: str
    bucket: str
    access_key_id: SecretStr
    secret_access_key: SecretStr
    region: str = "us-east-1"
    download_ttl_seconds: int = Field(default=300, ge=1, le=300)

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        try:
            url = urlsplit(self.endpoint_url)
            hostname = url.hostname
            _ = url.port
        except ValueError:
            raise ValueError("Invalid evidence storage endpoint") from None
        if (
            url.scheme not in {"http", "https"}
            or not hostname
            or url.username is not None
            or url.password is not None
            or url.path not in {"", "/"}
            or "?" in self.endpoint_url
            or "#" in self.endpoint_url
            or "\\" in self.endpoint_url
            or any(c.isspace() or ord(c) < 32 for c in self.endpoint_url)
            or (
                url.scheme == "http"
                and hostname not in {"localhost", "127.0.0.1", "::1", "minio"}
            )
        ):
            raise ValueError("Invalid evidence storage endpoint")
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", self.bucket)
            or not re.fullmatch(r"[a-z0-9-]{1,63}", self.region)
            or not self.access_key_id.get_secret_value().strip()
            or not self.secret_access_key.get_secret_value().strip()
        ):
            raise ValueError("Invalid evidence storage configuration")
        return self

    @classmethod
    def from_environment(cls) -> Self:
        try:
            ttl = os.environ.get("S3_DOWNLOAD_TTL_SECONDS", "300")
            if not re.fullmatch(r"[0-9]+", ttl):
                raise ValueError
            return cls(
                endpoint_url=os.environ["S3_ENDPOINT_URL"],
                bucket=os.environ["S3_BUCKET"],
                access_key_id=SecretStr(os.environ["S3_ACCESS_KEY_ID"]),
                secret_access_key=SecretStr(os.environ["S3_SECRET_ACCESS_KEY"]),
                region=os.environ.get("S3_REGION", "us-east-1"),
                download_ttl_seconds=int(ttl),
            )
        except (KeyError, ValueError):
            raise ValueError("Invalid evidence storage configuration") from None
