"""Strict manual wire values and detached, private aggregate representations."""

import re
import unicodedata
from datetime import UTC, date, datetime
from decimal import Context, Decimal, localcontext
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.transactions.currency import validate_currency

Direction = Literal["inflow", "outflow"]
Kind = Literal[
    "purchase", "income", "refund", "reimbursement", "transfer", "adjustment"
]
Status = Literal["confirmed", "voided"]
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_MONEY = r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,4})?"
_INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


class _TransactionError(Exception):
    code = "transaction_error"

    def __init__(self) -> None:
        super().__init__(self.code)


class InvalidTransactionRequest(_TransactionError):
    code = "validation_error"


class TransactionNotFound(_TransactionError):
    code = "not_found"


class TransactionPaymentMethodNotFound(_TransactionError):
    code = "not_found"


class TransactionPaymentMethodIneligible(_TransactionError):
    code = "payment_method_ineligible"


class TransactionVoided(_TransactionError):
    code = "transaction_voided"


class TransactionStateConflict(_TransactionError):
    code = "transaction_state_conflict"


class TransactionRelationsConflict(_TransactionError):
    code = "transaction_relations_conflict"


class TransactionUnavailable(_TransactionError):
    code = "transaction_unavailable"


class _PrivateModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )

    def __repr__(self) -> str:
        return "<private transaction record>"

    def __str__(self) -> str:
        return "<private transaction record>"


def parse_uuid(value: Any) -> UUID:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str) or _UUID.fullmatch(value) is None:
        raise ValueError("Invalid transaction identifier")
    return UUID(value)


def parse_date(value: Any) -> date:
    if type(value) is date:
        return value
    if (
        not isinstance(value, str)
        or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None
    ):
        raise ValueError("Invalid transaction date")
    return date.fromisoformat(value)


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Transaction timestamp must be aware")
    return value.astimezone(UTC)


def _instant(value: Any) -> datetime:
    if isinstance(value, datetime):
        return _utc(value)
    if (
        not isinstance(value, str)
        or _INSTANT.fullmatch(value) is None
        or value.endswith("-00:00")
    ):
        raise ValueError("Invalid transaction instant")
    if not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError("Invalid transaction instant")
    try:
        return _utc(datetime.fromisoformat(value))
    except (ValueError, OverflowError):
        raise ValueError("Invalid transaction instant") from None


def _money(value: str) -> str:
    if re.fullmatch(_MONEY, value) is None:
        raise ValueError("Invalid transaction amount")
    with localcontext(Context(prec=19)):
        return format(Decimal(value).quantize(Decimal("0.0001")), "f")


def _positive(value: str) -> str:
    if Decimal(value).is_zero():
        raise ValueError("Allocation amount must be positive")
    return value


def _label(value: str) -> str:
    if any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise ValueError("Invalid transaction label")
    value = value.strip()
    if not 1 <= len(value) <= 255:
        raise ValueError("Invalid transaction label")
    return value


def _search_text(value: str) -> str:
    if any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise ValueError("Invalid search text")
    return value


def normalize_notes(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _notes(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(
        unicodedata.category(c) == "Cs"
        or (unicodedata.category(c) == "Cc" and c not in "\n\t")
        for c in value
    ):
        raise ValueError("Invalid transaction notes")
    value = normalize_notes(value)
    if not 1 <= len(value) <= 4000 or len(value.encode("utf-8")) > 16000:
        raise ValueError("Invalid transaction notes")
    return value


def validate_direction_kind(*, direction: str, kind: str) -> None:
    if (kind == "purchase" and direction != "outflow") or (
        kind in {"income", "refund", "reimbursement"} and direction != "inflow"
    ):
        raise ValueError("Invalid transaction direction and kind")


WireUUID = Annotated[UUID, BeforeValidator(parse_uuid)]
BusinessDate = Annotated[date, BeforeValidator(parse_date)]
Instant = Annotated[datetime, BeforeValidator(_instant)]
MoneyString = Annotated[str, Field(pattern="^" + _MONEY + "$"), AfterValidator(_money)]
PositiveMoneyString = Annotated[MoneyString, AfterValidator(_positive)]
Currency = Annotated[
    str,
    Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$"),
    AfterValidator(validate_currency),
]
Label = Annotated[str, AfterValidator(_label)]
SearchText = Annotated[
    str, Field(min_length=1, max_length=255), AfterValidator(_search_text)
]
Notes = Annotated[str, AfterValidator(_notes)]


class ManualAllocationInput(_PrivateModel):
    category_id: WireUUID
    amount: PositiveMoneyString


class _OptionalInput(_PrivateModel):
    occurred_at: Instant | None = None
    merchant_display_name: Label | None = None
    source_name: Label | None = None
    payment_method_id: WireUUID | None = None
    notes: Notes | None = None


class TransactionCreate(_OptionalInput):
    direction: Direction
    transaction_kind: Kind
    amount: MoneyString
    currency: Currency
    occurred_on: BusinessDate
    allocations: Annotated[list[ManualAllocationInput], Field(max_length=100)]

    @model_validator(mode="after")
    def matrix(self) -> Self:
        validate_direction_kind(direction=self.direction, kind=self.transaction_kind)
        return self


class TransactionPatch(_OptionalInput):
    direction: Direction | SkipJsonSchema[None] = None
    transaction_kind: Kind | SkipJsonSchema[None] = None
    amount: MoneyString | SkipJsonSchema[None] = None
    currency: Currency | SkipJsonSchema[None] = None
    occurred_on: BusinessDate | SkipJsonSchema[None] = None
    allocations: (
        Annotated[list[ManualAllocationInput], Field(max_length=100)]
        | SkipJsonSchema[None]
    ) = None

    @field_validator(
        "direction",
        "transaction_kind",
        "amount",
        "currency",
        "occurred_on",
        "allocations",
        mode="before",
    )
    @classmethod
    def nonnull(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Transaction financial fields cannot be null")
        return value

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one transaction field required")
        if self.direction is not None and self.transaction_kind is not None:
            validate_direction_kind(
                direction=self.direction, kind=self.transaction_kind
            )
        return self


class PublicAllocation(_PrivateModel):
    category_id: UUID
    amount: MoneyString


class TransactionSummary(_PrivateModel):
    id: UUID
    direction: Direction
    transaction_kind: Kind
    amount: MoneyString
    currency: str
    occurred_on: date
    occurred_at: datetime | None
    merchant_display_name: str | None
    source_name: str | None
    payment_method_id: UUID | None
    status: Status
    created_at: datetime
    updated_at: datetime

    @field_validator("occurred_at", "created_at", "updated_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value)

    @field_serializer("occurred_at", "created_at", "updated_at")
    def timestamp(self, value: datetime | None) -> str | None:
        return (
            None
            if value is None
            else value.isoformat(timespec="microseconds").replace("+00:00", "Z")
        )


class TransactionItemPatch(_PrivateModel):
    category_id: WireUUID | None


class PublicTransactionItem(_PrivateModel):
    id: UUID
    item_order: int
    raw_description: str
    display_name: str | None
    quantity: MoneyString | None
    unit_price: MoneyString | None
    total_amount: MoneyString | None
    category_id: UUID | None
    user_confirmed: bool


class TransactionDetail(TransactionSummary):
    notes: str | None
    allocations: list[PublicAllocation]
    items: list[PublicTransactionItem] = Field(default_factory=list)


class TransactionListResponse(_PrivateModel):
    transactions: list[TransactionSummary]
    next_cursor: str | None


class TransactionCursor(_PrivateModel):
    occurred_on: date
    id: UUID


ReferenceFilter = (
    WireUUID | Annotated[tuple[WireUUID, ...], Field(min_length=1, max_length=20)]
)


def reference_ids(value: UUID | tuple[UUID, ...] | None) -> tuple[UUID, ...]:
    return () if value is None else (value,) if isinstance(value, UUID) else value


class TransactionListQuery(_PrivateModel):
    date_from: BusinessDate | None = None
    date_to: BusinessDate | None = None
    direction: Direction | None = None
    kind: Kind | None = None
    status: Literal["confirmed", "voided", "all"] = "all"
    category_id: ReferenceFilter | None = None
    payment_method_id: ReferenceFilter | None = None
    merchant_id: ReferenceFilter | None = None
    merchant_q: SearchText | None = None
    amount_min: MoneyString | None = None
    amount_max: MoneyString | None = None
    has_evidence: bool | None = None
    refund_linked: bool | None = None
    reimbursement: Annotated[str, Field(max_length=42)] | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    cursor: TransactionCursor | None = None

    @field_validator("category_id", "payment_method_id", "merchant_id")
    @classmethod
    def references(
        cls, value: UUID | tuple[UUID, ...] | None
    ) -> UUID | tuple[UUID, ...] | None:
        ids = tuple(sorted(set(reference_ids(value))))
        return ids[0] if len(ids) == 1 else ids or None

    @field_validator("reimbursement")
    @classmethod
    def reimbursement_filter(cls, value: str | None) -> str | None:
        if value is None or value in {"any", "none"}:
            return value
        if value.startswith("group:"):
            return "group:" + str(parse_uuid(value[6:]))
        if value in {
            "status:open",
            "status:submitted",
            "status:partially_reimbursed",
            "status:reimbursed",
            "status:closed",
            "status:cancelled",
        }:
            return value
        raise ValueError("Invalid reimbursement filter")

    @model_validator(mode="after")
    def range(self) -> Self:
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError("Invalid transaction date range")
        if (
            self.amount_min is not None
            and self.amount_max is not None
            and Decimal(self.amount_min) > Decimal(self.amount_max)
        ):
            raise ValueError("Invalid transaction amount range")
        return self


class TransactionEvidenceLink(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, frozen=True)
    transaction_id: UUID
    evidence_bundle_id: UUID
    relation_type: Literal["supports"]
    created_at: datetime
