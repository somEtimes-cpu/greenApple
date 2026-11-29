"""Bounded upload contracts; no client authority over ownership or storage keys."""

import os
from dataclasses import dataclass
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile

from app.storage import MAX_OBJECT_BYTES


class EvidenceNotFound(Exception):
    """No evidence exists in the authorized ledger."""


class EvidenceUploadError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code


class EvidenceCommitUnknown(Exception):
    """Commit may have succeeded; retain originals for reconciliation."""


class EvidenceReorderError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code


class EvidenceBundleBusy(Exception):
    """The bundle is being read; its stored objects may still be written."""

    code = "evidence_bundle_busy"


class EvidenceDeletionUnavailable(Exception):
    """The stored objects to remove could not be determined safely."""

    code = "evidence_deletion_unavailable"


class EvidenceReorder(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    file_ids: list[UUID] = Field(min_length=1)


class EvidenceUploadLimits(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    max_files: int = Field(default=20, ge=1, le=20)
    max_file_bytes: int = Field(default=MAX_OBJECT_BYTES, ge=1, le=MAX_OBJECT_BYTES)
    max_bundle_bytes: int = Field(
        default=100 * 1024 * 1024, ge=1, le=20 * MAX_OBJECT_BYTES
    )

    @classmethod
    def from_environment(cls) -> Self:
        try:
            values = {}
            for name in cls.model_fields:
                raw = os.environ.get("EVIDENCE_UPLOAD_" + name.upper())
                if raw is not None:
                    if not raw.isascii() or not raw.isdigit() or len(raw) > 10:
                        raise ValueError
                    values[name] = int(raw)
            return cls(**values)
        except ValueError:
            raise ValueError("Invalid evidence upload configuration") from None


class EvidenceUploadMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    source_type: Literal[
        "receipt_photo",
        "receipt_screenshot",
        "email_screenshot",
        "payment_screenshot",
        "pay_stub",
        "pdf",
        "handwritten_note",
        "bank_screenshot",
        "other",
    ] = "other"
    title: str | None = Field(default=None, max_length=255)


class UploadedEvidenceFile(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    id: UUID
    file_order: int = Field(ge=0)
    media_type: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_size_original: int = Field(gt=0)


class UploadedEvidenceBundle(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    status: Literal["uploaded"] = "uploaded"
    files: list[UploadedEvidenceFile]


@dataclass(frozen=True)
class StoredEvidenceFile:
    detail: UploadedEvidenceFile
    original_filename: str | None
    key: str


@dataclass(frozen=True)
class PreparedEvidenceFile:
    """A complete bounded spool whose hash, MIME and decoder validation succeeded."""

    upload: UploadFile
    sha256: str
    media_type: str
    byte_size: int
