"""Offline OCR fixture provider and the mandatory result-validation boundary."""

import os
from collections.abc import Mapping
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from pydantic import Field, TypeAdapter

from app.extraction_contracts import (
    DocumentExtraction,
    OCRProvider,
    ProcessedEvidenceFile,
)

_FILES: TypeAdapter[list[ProcessedEvidenceFile]] = TypeAdapter(
    Annotated[list[ProcessedEvidenceFile], Field(max_length=20)]
)


class ExtractionError(Exception):
    def __init__(self) -> None:
        super().__init__("extraction_failed")


class MockOCRProvider:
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
) -> DocumentExtraction:
    try:
        checked_files = _FILES.validate_python(files, strict=True)
        file_ids = {str(file.file_id) for file in checked_files}
        if (
            len(file_ids) != len(checked_files)
            or len({file.file_order for file in checked_files}) != len(checked_files)
            or sum(len(file.processing_bytes) for file in checked_files)
            > 100 * 1024 * 1024
        ):
            raise ValueError("Invalid extraction input")
        result = await provider.extract(
            bundle_id=bundle_id,
            files=sorted(checked_files, key=lambda file: file.file_order),
        )
        # Always revalidate nested instances, including model_construct/model_copy.
        return DocumentExtraction.model_validate(
            result, strict=True, context={"file_ids": file_ids}
        )
    except Exception:
        # Provider/validation exceptions may contain private OCR text.
        raise ExtractionError from None


def create_ocr_provider() -> OCRProvider:
    if os.environ.get("OCR_PROVIDER", "mock") != "mock":
        raise ValueError("Invalid OCR provider configuration")
    return MockOCRProvider()
