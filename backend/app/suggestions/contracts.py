"""Optional hints, never instructions to mutate financial facts."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.transactions.contracts import MoneyString, WireUUID
from app.transactions.relation_contracts import RelationCounterpart, RelationModel

SuggestionKind = Literal["refund", "reimbursement_group", "forgotten_expense"]
Reason = Literal[
    "same_merchant",
    "similar_merchant",
    "same_payment_method",
    "exact_amount",
    "exact_item_total",
    "recent_purchase",
    "exact_difference",
    "similar_payer",
    "after_submission",
    "open_claim",
    "usual_reimbursable_merchant",
    "usual_reimbursable_category",
    "expenses_total",
]


class DismissSuggestion(RelationModel):
    kind: SuggestionKind
    candidate_id: WireUUID


class TransactionSuggestion(RelationModel):
    candidate_id: UUID
    counterpart: RelationCounterpart
    score: Decimal = Field(ge=0, le=1)
    reasons: list[Reason]


class GroupCounterpart(RelationModel):
    id: UUID
    name: str
    currency: str
    remaining: MoneyString


class GroupSuggestion(RelationModel):
    candidate_id: UUID
    counterpart: GroupCounterpart
    score: Decimal = Field(ge=0, le=1)
    reasons: list[Reason]


class Suggestions(RelationModel):
    refund: list[TransactionSuggestion] = Field(default_factory=list, max_length=3)
    reimbursement_groups: list[GroupSuggestion] = Field(
        default_factory=list, max_length=3
    )
    forgotten_expenses: list[TransactionSuggestion] = Field(
        default_factory=list, max_length=5
    )
