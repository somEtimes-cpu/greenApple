"""Strict normalized concepts shared by explicit rules and semantic item labels."""

import unicodedata
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.merchants.service import normalize_merchant_name


def normalize_concept(value: str) -> str:
    if any(
        unicodedata.category(char) in {"Cc", "Cs"} and not char.isspace()
        for char in value
    ):
        raise ValueError("Invalid concept")
    normalized = normalize_merchant_name(value)
    if normalized is None or len(normalized) > 64:
        raise ValueError("Invalid concept")
    return normalized


ConceptKey = Annotated[
    str, AfterValidator(normalize_concept), Field(min_length=1, max_length=64)
]


class PreferenceWrite(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    concept_key: ConceptKey
    preferred_category_id: UUID


class PreferenceResponse(PreferenceWrite):
    id: UUID
    source: Literal["user", "learned"]
    confidence: Decimal
    observation_count: int
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class PreferenceList(BaseModel):
    preferences: list[PreferenceResponse]
    next_after: UUID | None = None


class PreferenceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=100, ge=1, le=100)
    after: UUID | None = None
