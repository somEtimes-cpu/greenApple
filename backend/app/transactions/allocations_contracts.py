"""Strict internal values only; no wire DTO or publication semantics."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Context, Decimal, DecimalException, localcontext
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.transaction_allocation import AllocationSource


class _PrivateRecord(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        strict=True,
        extra="forbid",
        revalidate_instances="always",
        hide_input_in_errors=True,
    )

    def __repr__(self) -> str:
        return "<private allocation record>"

    def __str__(self) -> str:
        return "<private allocation record>"


def _exact_decimal(value: Decimal, maximum: Decimal, *, positive: bool) -> Decimal:
    if (
        not value.is_finite()
        or value < 0
        or value > maximum
        or (positive and value.is_zero())
    ):
        raise ValueError("Invalid allocation decimal")
    try:
        with localcontext(Context(prec=19)):
            canonical = value.quantize(Decimal("0.0001"))
            if canonical == value:
                return canonical.copy_abs() if canonical.is_zero() else canonical
    except DecimalException:
        pass
    raise ValueError("Invalid allocation decimal")


def validate_allocation_amount(value: Decimal) -> Decimal:
    return _exact_decimal(value, Decimal("999999999999999.9999"), positive=True)


def sum_allocation_amounts(amounts: Sequence[Decimal]) -> Decimal:
    with localcontext(Context(prec=19 + len(str(max(len(amounts), 1))))):
        return sum(amounts, start=Decimal(0))


def require_allocation_total(
    total: Decimal, amount: Decimal, *, stored: bool = False
) -> None:
    if total != amount:
        if stored:
            raise AllocationInvariantError
        raise AllocationTotalMismatch


class AllocationInput(_PrivateRecord):
    category_id: UUID
    amount: Decimal
    source: AllocationSource
    confidence: Decimal | None
    user_confirmed: bool

    @field_validator("amount")
    @classmethod
    def exact_amount(cls, value: Decimal) -> Decimal:
        return validate_allocation_amount(value)

    @field_validator("confidence")
    @classmethod
    def exact_confidence(cls, value: Decimal | None) -> Decimal | None:
        return (
            None
            if value is None
            else _exact_decimal(value, Decimal("1"), positive=False)
        )


class AllocationRecord(AllocationInput):
    id: UUID
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("Allocation timestamp must be aware")
        return value.astimezone(UTC)


class AllocationSetResult(_PrivateRecord):
    allocations: tuple[AllocationRecord, ...]
    changed: bool


class _AllocationError(Exception):
    code = "allocation_error"

    def __init__(self) -> None:
        super().__init__(self.code)


class InvalidAllocationInput(_AllocationError):
    code = "invalid_allocation_input"


class AllocationTransactionNotFound(_AllocationError):
    code = "allocation_transaction_not_found"


class AllocationCategoryNotFound(_AllocationError):
    code = "allocation_category_not_found"


class AllocationTotalMismatch(_AllocationError):
    code = "allocation_total_mismatch"


class AllocationCategoryIneligible(_AllocationError):
    code = "allocation_category_ineligible"


class AllocationStateConflict(_AllocationError):
    code = "allocation_state_conflict"


class AllocationTransactionContractError(_AllocationError):
    code = "allocation_transaction_contract_error"


class AllocationInvariantError(_AllocationError):
    code = "allocation_invariant_error"
