"""Strict supported metadata, not universal DLP. Representations omit payloads."""

import re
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
    field_validator,
    model_validator,
)
from pydantic.config import JsonDict
from pydantic.json_schema import SkipJsonSchema

PaymentMethodStatus = Literal["active", "inactive", "all"]


class DescriptorLimitExceeded(ValueError):
    def __init__(self) -> None:
        super().__init__("Invalid payment method descriptors")


def validate_descriptors(
    *, nickname: str | None, network: str | None, institution: str | None
) -> None:
    if (
        sum(
            unicodedata.category(c) == "Nd"
            for value in (nickname, network, institution)
            for c in (value or "")
        )
        >= 12
    ):
        raise DescriptorLimitExceeded


def _descriptor(value: str, limit: int) -> str:
    value = value.strip()
    if not 1 <= len(value) <= limit or any(
        unicodedata.category(c) in {"Cc", "Cs"} for c in value
    ):
        raise ValueError("Invalid payment method descriptor")
    return value


def _last_four(value: str) -> str:
    if re.fullmatch(r"[0-9]{4}", value) is None:
        raise ValueError("Invalid last four")
    return value


Nickname = Annotated[str, AfterValidator(lambda v: _descriptor(v, 100))]
Network = Annotated[str, AfterValidator(lambda v: _descriptor(v, 32))]
Institution = Annotated[str, AfterValidator(lambda v: _descriptor(v, 120))]
LastFour = Annotated[str, AfterValidator(_last_four)]


class _PrivateModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    def __repr__(self) -> str:
        return f"<{type(self).__name__}: redacted>"

    def __str__(self) -> str:
        return self.__repr__()


class CashCreate(_PrivateModel):
    type: Literal["cash"]
    nickname: Nickname | None = None

    @model_validator(mode="after")
    def descriptors(self) -> Self:
        validate_descriptors(nickname=self.nickname, network=None, institution=None)
        return self


class CardCreate(_PrivateModel):
    type: Literal["card"]
    last_four: LastFour
    network: Network | None = None
    nickname: Nickname | None = None
    institution: Institution | None = None

    @model_validator(mode="after")
    def descriptors(self) -> Self:
        validate_descriptors(
            nickname=self.nickname, network=self.network, institution=self.institution
        )
        return self


PaymentMethodCreate = Annotated[CashCreate | CardCreate, Field(discriminator="type")]


def _omit_default(schema: JsonDict) -> None:
    schema.pop("default", None)


class PaymentMethodPatch(_PrivateModel):
    nickname: Nickname | None = None
    network: Network | None = None
    institution: Institution | None = None
    active: StrictBool | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_omit_default
    )

    @field_validator("active", mode="before")
    @classmethod
    def nonnull_active(cls, value: object) -> object:
        if value is None:
            raise ValueError("Active cannot be null")
        return value

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        return self


class PaymentMethodResponse(_PrivateModel):
    id: UUID
    type: Literal["cash", "card"]
    network: Network | None
    nickname: Nickname | None
    last_four: LastFour | None
    institution: Institution | None
    active: StrictBool
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def metadata(self) -> Self:
        if (self.type == "card" and self.last_four is None) or (
            self.type == "cash"
            and any(
                v is not None for v in (self.network, self.last_four, self.institution)
            )
        ):
            raise ValueError("Invalid payment metadata")
        validate_descriptors(
            nickname=self.nickname, network=self.network, institution=self.institution
        )
        return self


class PaymentMethodListResponse(_PrivateModel):
    payment_methods: list[PaymentMethodResponse]
