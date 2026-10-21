"""Objective extraction data only; receipt text is never an instruction."""

import re
from decimal import Decimal, localcontext
from typing import Annotated, Literal, Protocol, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationInfo,
    model_validator,
)

EXTRACTION_VERSION = "2"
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


def _file_id(value: str, info: ValidationInfo) -> str:
    _sources([value], info)
    return value


def _bounding_box(value: list[Decimal]) -> list[Decimal]:
    x, y, width, height = value
    # Exact bounds must not depend on the caller's Decimal rounding context.
    with localcontext() as context:
        context.prec = 130
        if width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
            raise ValueError("Invalid extraction bounding box")
    return value


def _line_indexes(value: list[int]) -> list[int]:
    if value != sorted(set(value)):
        raise ValueError("Invalid overlap line indexes")
    return value


ExtractionDecimal = Annotated[Decimal, BeforeValidator(_decimal)]
Confidence = Annotated[ExtractionDecimal, Field(ge=0, le=1)]
FileID = Annotated[str, Field(min_length=36, max_length=36), AfterValidator(_file_id)]
LineIndex = Annotated[int, Field(ge=0)]
LineIndexes = Annotated[
    list[LineIndex], Field(min_length=1, max_length=500), AfterValidator(_line_indexes)
]
BoundingBox = Annotated[
    list[Confidence], Field(min_length=4, max_length=4), AfterValidator(_bounding_box)
]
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


class ExtractedItemSource(_ExtractionModel):
    evidence_file_id: FileID
    line_index: LineIndex
    bounding_box: BoundingBox | None = None
    raw_text: str | None = Field(default=None, max_length=4096)
    confidence: Confidence


class ExtractedItem(_ExtractionModel):
    raw_description: str = Field(max_length=1024)
    quantity: ExtractionDecimal | None = None
    unit_price: ExtractionDecimal | None = None
    total_amount: ExtractionDecimal | None = None
    confidence: Confidence
    sources: list[ExtractedItemSource] = Field(default_factory=list, max_length=20)


class ExtractionOverlap(_ExtractionModel):
    earlier_file_id: FileID
    later_file_id: FileID
    earlier_line_indexes: LineIndexes
    later_line_indexes: LineIndexes
    status: Literal["merged", "possible"]
    method: Literal["exact_boundary_run"] = "exact_boundary_run"

    @model_validator(mode="after")
    def distinct_files(self) -> Self:
        if self.earlier_file_id == self.later_file_id:
            raise ValueError("Invalid overlap files")
        if self.status == "merged" and len(self.earlier_line_indexes) != len(
            self.later_line_indexes
        ):
            raise ValueError("Invalid merged overlap indexes")
        return self


class DocumentExtraction(_ExtractionModel):
    merchant_raw: ConfidenceField[str] | None = None
    date_raw: ConfidenceField[str] | None = None
    total: ConfidenceField[Money] | None = None
    subtotal: ConfidenceField[Money] | None = None
    tax: ConfidenceField[Money] | None = None
    tip: ConfidenceField[Money] | None = None
    payment_raw: ConfidenceField[str] | None = None
    items: list[ExtractedItem] = Field(default_factory=list, max_length=500)
    overlaps: list[ExtractionOverlap] = Field(
        default_factory=list, max_length=2 * (MAX_EXTRACTION_FILES - 1)
    )
    raw_text: str | None = Field(default=None, max_length=100_000)


class ProcessedEvidenceFile(_ExtractionModel):
    """Caller loads a verified processing derivative with fresh ledger scoping."""

    file_id: UUID
    file_order: int = Field(ge=0)
    page_number: int = Field(default=1, ge=1, le=MAX_EXTRACTION_FILES)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    processing_bytes: bytes = Field(min_length=1, max_length=20 * 1024 * 1024)


_FILES: TypeAdapter[list[ProcessedEvidenceFile]] = TypeAdapter(
    Annotated[list[ProcessedEvidenceFile], Field(max_length=MAX_EXTRACTION_FILES)]
)


def validate_processing_files(
    files: list[ProcessedEvidenceFile],
) -> list[ProcessedEvidenceFile]:
    checked = _FILES.validate_python(files, strict=True)
    ordered = sorted(checked, key=lambda file: (file.file_order, file.page_number))
    orders: dict[int, UUID] = {}
    counts: dict[UUID, int] = {}
    file_orders: dict[UUID, int] = {}
    for file in ordered:
        if (
            orders.setdefault(file.file_order, file.file_id) != file.file_id
            or file_orders.setdefault(file.file_id, file.file_order) != file.file_order
            or file.page_number != counts.get(file.file_id, 0) + 1
        ):
            raise ValueError("Invalid extraction input")
        counts[file.file_id] = file.page_number
    if sum(len(file.processing_bytes) for file in ordered) > MAX_EXTRACTION_BYTES:
        raise ValueError("Invalid extraction input")
    return ordered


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
