"""Strict monthly reference values and detached, private wire representations."""

import re
import unicodedata
from datetime import UTC, datetime
from decimal import Context, Decimal, DecimalException, localcontext
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    field_serializer,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.transactions.currency import validate_currency


class _MonthlyTargetError(Exception):
    code = "monthly_target_error"

    def __init__(self) -> None:
        super().__init__(self.code)


class InvalidMonthlyTargetRequest(_MonthlyTargetError):
    code = "validation_error"


class MonthlyTargetNotFound(_MonthlyTargetError):
    code = "not_found"


class MonthlyTargetConflict(_MonthlyTargetError):
    code = "monthly_target_conflict"


class MonthlyTargetStateConflict(_MonthlyTargetError):
    code = "monthly_target_state_conflict"


class MonthlyTargetUnavailable(_MonthlyTargetError):
    code = "monthly_target_unavailable"


def _month(value: str) -> str:
    if (
        re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", value) is None
        or value[:4] == "0000"
    ):
        raise ValueError("Invalid monthly target month")
    return value


def parse_target_month(value: object) -> str:
    result = None
    if isinstance(value, str):
        try:
            result = _month(value)
        except ValueError:
            pass
    if result is None:
        raise InvalidMonthlyTargetRequest from None
    return result


def _amount(value: str) -> str:
    if re.fullmatch(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?", value) is None:
        raise ValueError("Invalid monthly target amount")
    integer, _, fraction = value.partition(".")
    return integer + "." + fraction.ljust(4, "0")


def parse_target_amount(value: object) -> str:
    result = None
    if isinstance(value, str):
        try:
            result = _amount(value)
        except ValueError:
            pass
    if result is None:
        raise InvalidMonthlyTargetRequest from None
    return result


def format_target_money(value: Decimal) -> str:
    if (
        not isinstance(value, Decimal)
        or not value.is_finite()
        or value < 0
        or value > Decimal("999999999999999.9999")
    ):
        raise MonthlyTargetStateConflict
    if value.is_zero():
        return "0.0000"
    result = None
    try:
        with localcontext(Context(prec=19)):
            canonical = value.quantize(Decimal("0.0001"))
            if canonical == value:
                result = format(canonical, "f")
    except DecimalException:
        pass
    if result is None:
        raise MonthlyTargetStateConflict from None
    return result


def _notes(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) > 500 or any(
        unicodedata.category(character) in {"Cc", "Cs"} for character in value
    ):
        raise ValueError("Invalid monthly target notes")
    return value or None


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


Month = Annotated[str, AfterValidator(_month)]
Amount = Annotated[str, AfterValidator(_amount)]
Currency = Annotated[str, AfterValidator(validate_currency)]
Notes = Annotated[str | None, AfterValidator(_notes)]
Instant = Annotated[AwareDatetime, AfterValidator(_utc)]


class _PrivateModel(BaseModel):
    model_config = ConfigDict(
        strict=True, frozen=True, extra="forbid", hide_input_in_errors=True
    )

    def __repr__(self) -> str:
        return "<private monthly target record>"

    def __str__(self) -> str:
        return "<private monthly target record>"


class TargetSelectionQuery(_PrivateModel):
    month: Month
    currency: Currency


class MonthlyTargetCreate(TargetSelectionQuery):
    target_amount: Amount
    notes: Notes = None


class MonthlyTargetPatch(_PrivateModel):
    target_amount: Amount | SkipJsonSchema[None] = None
    notes: Notes = None

    @field_validator("target_amount", mode="before")
    @classmethod
    def nonnull(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Monthly target amount cannot be null")
        return value

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one monthly target field required")
        return self


class MonthlyTargetResponse(_PrivateModel):
    id: UUID
    month: Month
    currency: Currency
    target_amount: Amount
    notes: Notes
    created_at: Instant
    updated_at: Instant

    @field_serializer("created_at", "updated_at")
    def serialize_timestamp(self, value: datetime) -> str:
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


class TargetSelectionResponse(TargetSelectionQuery):
    target: MonthlyTargetResponse | None

    @model_validator(mode="after")
    def matching_selection(self) -> Self:
        if self.target is not None and (
            self.target.month != self.month or self.target.currency != self.currency
        ):
            raise ValueError("Monthly target selection mismatch")
        return self


class TargetCleared(_PrivateModel):
    cleared: Literal[True]

    @field_validator("cleared", mode="before")
    @classmethod
    def true_only(cls, value: Any) -> Any:
        if value is not True:
            raise ValueError("Invalid monthly target acknowledgement")
        return value
