"""Objective extraction data only; receipt text is never an instruction."""

import re
from decimal import Decimal
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
)

EXTRACTION_VERSION = "1"
MAX_EXTRACTION_BYTES = 100 * 1024 * 1024
MAX_EXTRACTION_FILES = 20


def _decimal(value: object) -> Decimal:
    if isinstance(value, str):
        if len(value) > 64 or re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value) is None:
            raise ValueError("Invalid extraction decimal")
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("Invalid extraction decimal")
    parts = value.as_tuple()
    if (
        len(parts.digits) > 64
        or not isinstance(parts.exponent, int)
        or not -64 <= parts.exponent <= 64
        or value.adjusted() > 63
    ):
        raise ValueError("Invalid extraction decimal")
    return value


def _sources(value: list[str], info: ValidationInfo) -> list[str]:
    if info.context is not None and not set(value) <= info.context["file_ids"]:
        raise ValueError("Invalid extraction sources")
    return value


ExtractionDecimal = Annotated[Decimal, BeforeValidator(_decimal)]
Confidence = Annotated[ExtractionDecimal, Field(ge=0, le=1)]
Sources = Annotated[
    list[Annotated[str, Field(min_length=36, max_length=36)]],
    Field(max_length=20),
    AfterValidator(_sources),
]


class _ExtractionModel(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        revalidate_instances="always",
        frozen=True,
        hide_input_in_errors=True,
        str_max_length=512,
    )

    def __repr__(self) -> str:
        return "<private extraction data>"

    def __str__(self) -> str:
        return "<private extraction data>"


class ConfidenceField[T](_ExtractionModel):
    value: T
    confidence: Confidence
    sources: Sources = Field(default_factory=list)


class Money(_ExtractionModel):
    amount: Annotated[ExtractionDecimal, Field(ge=0)]
    currency: str = Field(min_length=3, max_length=3)


class ExtractedItem(_ExtractionModel):
    raw_description: str = Field(max_length=1024)
    quantity: ExtractionDecimal | None = None
    unit_price: ExtractionDecimal | None = None
    total_amount: ExtractionDecimal | None = None
    confidence: Confidence
    sources: Sources = Field(default_factory=list)


class DocumentExtraction(_ExtractionModel):
    merchant_raw: ConfidenceField[str] | None = None
    date_raw: ConfidenceField[str] | None = None
    total: ConfidenceField[Money] | None = None
    subtotal: ConfidenceField[Money] | None = None
    tax: ConfidenceField[Money] | None = None
    tip: ConfidenceField[Money] | None = None
    payment_raw: ConfidenceField[str] | None = None
    items: list[ExtractedItem] = Field(default_factory=list, max_length=500)
    raw_text: str | None = Field(default=None, max_length=100_000)


class ProcessedEvidenceFile(_ExtractionModel):
    """Caller loads a verified processing derivative with fresh ledger scoping."""

    file_id: UUID
    file_order: int = Field(ge=0)
    media_type: Literal["image/png", "image/jpeg", "image/webp", "application/pdf"]
    processing_bytes: bytes = Field(min_length=1, max_length=20 * 1024 * 1024)


class OCRProvider(Protocol):
    @property
    def provider(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    @property
    def model_version(self) -> str | None: ...

    @property
    def extraction_version(self) -> str: ...

    async def extract(
        self, *, bundle_id: UUID, files: list[ProcessedEvidenceFile]
    ) -> DocumentExtraction: ...
