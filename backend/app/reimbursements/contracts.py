"""Strict, private reimbursement inputs and detached responses."""

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.transactions.contracts import (
    BusinessDate,
    Currency,
    Direction,
    Kind,
    Label,
    MoneyString,
    Notes,
    PositiveMoneyString,
    Status,
    WireUUID,
)

GroupStatus = Literal[
    "open", "submitted", "partially_reimbursed", "reimbursed", "closed", "cancelled"
]
ClaimStatus = Literal[
    "planned",
    "submitted",
    "approved",
    "partially_approved",
    "rejected",
    "personal",
    "unresolved",
]


class InvalidReimbursement(Exception):
    pass


class ReimbursementConflict(Exception):
    pass


class ReimbursementLimitExceeded(Exception):
    pass


class ReimbursementModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )

    def __repr__(self) -> str:
        return "<private reimbursement>"

    def __str__(self) -> str:
        return "<private reimbursement>"


class GroupInput(ReimbursementModel):
    @model_validator(mode="before")
    @classmethod
    def ignore_derived_amount(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: val for key, val in value.items() if key != "reimbursed_amount"
            }
        return value


class GroupCreate(GroupInput):
    name: Label
    currency: Currency
    description: Notes | None = None
    group_type: Annotated[Label, Field(max_length=64)] | None = None
    start_date: BusinessDate | None = None
    end_date: BusinessDate | None = None

    @model_validator(mode="after")
    def dates(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Invalid date range")
        return self


class GroupPatch(GroupInput):
    name: Label | None = None
    currency: Currency | None = None
    description: Notes | None = None
    group_type: Annotated[Label, Field(max_length=64)] | None = None
    start_date: BusinessDate | None = None
    end_date: BusinessDate | None = None

    @model_validator(mode="after")
    def required_values(self) -> Self:
        if any(
            name in self.model_fields_set and getattr(self, name) is None
            for name in ("name", "currency")
        ):
            raise ValueError("Required group value")
        return self


class GroupStatusChange(GroupInput):
    status: GroupStatus
    submitted_amount: MoneyString | None = None
    approved_amount: MoneyString | None = None

    @model_validator(mode="after")
    def submitted_nonnull(self) -> Self:
        if (
            "submitted_amount" in self.model_fields_set
            and self.submitted_amount is None
        ):
            raise ValueError("Submitted amount cannot be null")
        return self


class ExpensePut(ReimbursementModel):
    reimbursable_amount: MoneyString | None = None
    claim_status: ClaimStatus = "planned"

    @model_validator(mode="after")
    def amount_nonnull(self) -> Self:
        if (
            "reimbursable_amount" in self.model_fields_set
            and self.reimbursable_amount is None
        ):
            raise ValueError("Reimbursable amount cannot be null")
        return self


class PaymentPut(ReimbursementModel):
    applied_amount: PositiveMoneyString


class GroupListQuery(ReimbursementModel):
    status: GroupStatus | None = None
    cursor: WireUUID | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class MemberQuery(ReimbursementModel):
    member_limit: Annotated[int, Field(ge=1, le=100)] = 50
    expense_cursor: WireUUID | None = None
    payment_cursor: WireUUID | None = None


class GroupSummary(ReimbursementModel):
    id: UUID
    ledger_id: UUID
    name: str
    description: str | None
    group_type: str | None
    start_date: date | None
    end_date: date | None
    status: GroupStatus
    currency: str
    submitted_amount: MoneyString | None
    approved_amount: MoneyString | None
    reimbursed_amount: MoneyString
    difference: str | None
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None


class Counterpart(ReimbursementModel):
    id: UUID
    occurred_on: date
    merchant_display_name: str | None
    amount: MoneyString
    currency: str
    direction: Direction
    transaction_kind: Kind
    status: Status


class ExpenseMember(ReimbursementModel):
    transaction_id: UUID
    reimbursable_amount: MoneyString
    claim_status: ClaimStatus
    created_at: datetime
    active: bool
    counterpart: Counterpart


class PaymentMember(ReimbursementModel):
    transaction_id: UUID
    applied_amount: PositiveMoneyString
    created_at: datetime
    active: bool
    kind_warning: bool
    counterpart: Counterpart


class GroupDetail(GroupSummary):
    expense_total: str
    expenses: list[ExpenseMember]
    payments: list[PaymentMember]
    next_expense_cursor: UUID | None
    next_payment_cursor: UUID | None


class PaymentPutResult(GroupDetail):
    kind_warning: bool


class GroupPage(ReimbursementModel):
    items: list[GroupSummary]
    next_cursor: UUID | None
