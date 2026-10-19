import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)
from pydantic.config import JsonDict
from pydantic.json_schema import SkipJsonSchema

CategoryStatus = Literal["active", "inactive", "all"]
DirectionScope = Literal["outflow", "inflow", "both"]


def _name(value: str) -> str:
    name = value.strip()
    if not 1 <= len(name) <= 100 or any(
        unicodedata.category(c) in {"Cc", "Cs"} for c in name
    ):
        raise ValueError("Invalid category name")
    return name


CategoryName = Annotated[str, AfterValidator(_name)]
SortOrder = Annotated[StrictInt, Field(ge=-2147483648, le=2147483647)]


def _omit_default(schema: JsonDict) -> None:
    schema.pop("default", None)


class CategoryCreate(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    name: CategoryName
    direction_scope: DirectionScope
    sort_order: SortOrder = 0


class CategoryPatch(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    name: CategoryName | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_omit_default
    )
    sort_order: SortOrder | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_omit_default
    )
    is_active: StrictBool | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_omit_default
    )

    @field_validator("name", "sort_order", "is_active", mode="before")
    @classmethod
    def nonnull(cls, value: object) -> object:
        if value is None:
            raise ValueError("Category fields cannot be null")
        return value

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one category field is required")
        return self


class CategoryResponse(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    id: UUID
    name: str = Field(min_length=1, max_length=100)
    direction_scope: DirectionScope
    is_active: StrictBool
    is_system: StrictBool
    sort_order: SortOrder
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class CategoryListResponse(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    categories: list[CategoryResponse]
