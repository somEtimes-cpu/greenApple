"""Exact wire contracts for manually confirmed transaction relations."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.transactions.contracts import (
    Direction,
    MoneyString,
    PositiveMoneyString,
    WireUUID,
)

RelationType = Literal["refund_of", "reversal_of", "duplicate_of", "related_to"]


class InvalidRelation(Exception):
    pass


class RefundLimitExceeded(Exception):
    pass


class RelationConflict(Exception):
    pass


class RelationModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, strict=True, extra="forbid", hide_input_in_errors=True
    )

    def __repr__(self) -> str:
        return "<private transaction relation>"

    def __str__(self) -> str:
        return "<private transaction relation>"


class RelationCreate(RelationModel):
    to_transaction_id: WireUUID
    relation_type: RelationType
    amount: PositiveMoneyString | None = None


class RelationResponse(RelationModel):
    id: UUID
    from_transaction_id: UUID
    to_transaction_id: UUID
    relation_type: RelationType
    amount: PositiveMoneyString | None
    user_confirmed: bool
    created_at: datetime


class RelationCounterpart(RelationModel):
    id: UUID
    occurred_on: date
    merchant_display_name: str | None
    amount: MoneyString
    currency: str
    direction: Direction


class RelationListItem(RelationResponse):
    active: bool
    counterpart: RelationCounterpart


class RelationPage(RelationModel):
    items: list[RelationListItem]
    next_cursor: UUID | None
    refunded_total: MoneyString | None
    refundable_remaining: MoneyString | None
