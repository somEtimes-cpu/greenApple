"""Bounded management reads; numeric signals retain their Decimal wire strings."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class PageQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=20, ge=1, le=100)
    cursor: UUID | None = None


class MappingQuery(PageQuery):
    merchant_id: UUID | None = None


class MerchantQuery(PageQuery):
    query: str = Field(default="", max_length=255)


class MappingResponse(BaseModel):
    id: UUID
    merchant_id: UUID
    merchant_name: str
    descriptor_example: str
    preferred_category_id: UUID | None
    category_name: str | None
    observation_count: int
    correction_count: int
    confidence: Decimal
    last_seen_at: datetime


class MappingPage(BaseModel):
    items: list[MappingResponse]
    next_cursor: UUID | None = None


class MerchantResponse(BaseModel):
    id: UUID
    name: str
    transaction_count: int


class MerchantPage(BaseModel):
    items: list[MerchantResponse]
    next_cursor: UUID | None = None


class ProfileCategory(BaseModel):
    category_id: UUID
    category_name: str
    transaction_count: int
    share: Decimal

    @field_serializer("share", when_used="json")
    def serialize_share(self, value: Decimal) -> str:
        return format(value, ".8f")


class CategoryProfile(BaseModel):
    merchant_id: UUID
    merchant_name: str
    as_of: date
    categories: list[ProfileCategory]
