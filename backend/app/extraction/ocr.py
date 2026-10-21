"""Offline OCR fixture provider and the mandatory result-validation boundary."""

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any
from uuid import UUID

from app.extraction.contracts import (
    EXTRACTION_VERSION,
    DocumentExtraction,
    OCRProvider,
    ProcessedEvidenceFile,
    validate_processing_files,
)
from app.extraction.overlap import resolve_overlaps

PROVIDER_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class ExtractionResult:
    raw_output: dict[str, Any] = field(repr=False)
    normalized_output: DocumentExtraction = field(repr=False)


class ExtractionError(Exception):
    def __init__(self) -> None:
        super().__init__("extraction_failed")


class ExtractionUnavailable(ExtractionError):
    """A sanitized transient provider failure eligible for bounded job retries."""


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
        ordered_files = validate_processing_files(files)
        ordered_file_ids = list(
            dict.fromkeys(str(file.file_id) for file in ordered_files)
        )
        file_ids = set(ordered_file_ids)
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
    except (ExtractionUnavailable, TimeoutError):
        raise ExtractionUnavailable from None
    except Exception:
        # Provider/validation exceptions may contain private OCR text.
        raise ExtractionError from None


def create_ocr_provider() -> OCRProvider:
    match os.environ.get("OCR_PROVIDER", "mock"):
        case "mock":
            return MockOCRProvider()
        case "gemini":
            from app.extraction.gemini import GeminiOCRProvider

            return GeminiOCRProvider(
                api_key=os.environ.get("GEMINI_API_KEY", ""),
                model=os.environ.get("GEMINI_EXTRACTION_MODEL", ""),
            )
        case _:
            raise ValueError("Invalid OCR provider configuration")
