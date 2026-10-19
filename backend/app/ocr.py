"""Offline OCR fixture provider and the mandatory result-validation boundary."""

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, TypeAdapter

from app.extraction_contracts import (
    EXTRACTION_VERSION,
    MAX_EXTRACTION_BYTES,
    MAX_EXTRACTION_FILES,
    DocumentExtraction,
    OCRProvider,
    ProcessedEvidenceFile,
)
from app.extraction_overlap import resolve_overlaps

_FILES: TypeAdapter[list[ProcessedEvidenceFile]] = TypeAdapter(
    Annotated[list[ProcessedEvidenceFile], Field(max_length=MAX_EXTRACTION_FILES)]
)
PROVIDER_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class ExtractionResult:
    raw_output: dict[str, Any] = field(repr=False)
    normalized_output: DocumentExtraction = field(repr=False)


class ExtractionError(Exception):
    def __init__(self) -> None:
        super().__init__("extraction_failed")


class MockOCRProvider:
    @property
    def provider(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return "fixture"

    @property
    def model_version(self) -> str:
        return "1"

    @property
    def extraction_version(self) -> str:
        return EXTRACTION_VERSION

    def __init__(
        self,
        fixtures: Mapping[tuple[str, ...], DocumentExtraction] | None = None,
    ) -> None:
        self._fixtures = dict(fixtures or {})

    async def extract(
        self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
    ) -> DocumentExtraction:
        signature = tuple(sha256(file.processing_bytes).hexdigest() for file in files)
        return self._fixtures.get(signature, DocumentExtraction())


async def extract_document(
    provider: OCRProvider, files: list[ProcessedEvidenceFile], *, bundle_id: UUID
) -> ExtractionResult:
    try:
        checked_files = _FILES.validate_python(files, strict=True)
        file_ids = {str(file.file_id) for file in checked_files}
        if (
            len(file_ids) != len(checked_files)
            or len({file.file_order for file in checked_files}) != len(checked_files)
            or sum(len(file.processing_bytes) for file in checked_files)
            > MAX_EXTRACTION_BYTES
        ):
            raise ValueError("Invalid extraction input")
        ordered_files = sorted(checked_files, key=lambda file: file.file_order)
        ordered_file_ids = [str(file.file_id) for file in ordered_files]
        async with asyncio.timeout(PROVIDER_TIMEOUT_SECONDS):
            result = await provider.extract(
                bundle_id=bundle_id,
                files=ordered_files,
            )
        if type(result) is not DocumentExtraction:
            raise ExtractionError
        raw_output = result.model_dump(mode="json", warnings="error")
        # Always revalidate nested instances, including model_construct/model_copy.
        validated = DocumentExtraction.model_validate(
            result, strict=True, context={"file_ids": file_ids}
        )
        normalized = DocumentExtraction.model_validate(
            resolve_overlaps(validated, ordered_file_ids=ordered_file_ids),
            strict=True,
            context={"file_ids": file_ids},
        )
        return ExtractionResult(raw_output=raw_output, normalized_output=normalized)
    except Exception:
        # Provider/validation exceptions may contain private OCR text.
        raise ExtractionError from None


def create_ocr_provider() -> OCRProvider:
    if os.environ.get("OCR_PROVIDER", "mock") != "mock":
        raise ValueError("Invalid OCR provider configuration")
    return MockOCRProvider()
