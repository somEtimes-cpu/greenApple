"""Bounded semantic suggestions; proposal_validation owns financial/ownership rules."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Protocol, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, Field, JsonValue, model_validator

from app.category_preferences.contracts import ConceptKey
from app.extraction.contracts import (
    Confidence,
    DocumentExtraction,
    ExtractedItemSource,
    ExtractionDecimal,
    _ExtractionModel,
)
from app.transactions.contracts import Currency, Direction, Kind


def _amount(value: Decimal) -> Decimal:
    # Pydantic's digit checks normalize under the caller's Decimal context.
    exponent = value.as_tuple().exponent
    if (
        not isinstance(exponent, int)
        or exponent < -4
        or value >= Decimal("1000000000000000")
    ):
        raise ValueError("Invalid semantic amount")
    return value


def _plain_name(value: str) -> str:
    name = " ".join(value.split())
    if not name or not name.isprintable():
        raise ValueError("invalid item name")
    return name


# A readable item name from the model; the receipt's own text stays in description.
ItemName = Annotated[
    str, Field(min_length=1, max_length=120), AfterValidator(_plain_name)
]
Amount = Annotated[
    ExtractionDecimal,
    AfterValidator(_amount),
    Field(ge=0, max_digits=19, decimal_places=4),
]
LABEL_MAX_LENGTH = 255
Label = Annotated[str, Field(min_length=1, max_length=LABEL_MAX_LENGTH)]
RawUserInput = Annotated[str, Field(max_length=4000)]
ReviewReason = Literal[
    "missing_total",
    "missing_date",
    "missing_currency",
    "missing_direction",
    "missing_transaction_kind",
    "unclassified",
    "unknown_category",
    "category_direction_mismatch",
    "allocation_mismatch",
    "unallocated_remainder",
    "amount_differs_from_receipt",
    "currency_differs_from_receipt",
    "item_sum_mismatch",
    "future_date",
    "direction_kind_conflict",
    "unsupported_reimbursement",
    "unknown_payment_method",
    "ambiguous_amount",
    "ambiguous_currency",
]
RationaleCode = Literal["unclassified"]


def _timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Invalid semantic timezone") from None
    return value


class TransactionCandidate(_ExtractionModel):
    direction: Direction | None
    transaction_kind: Kind | None
    amount: Amount | None
    currency: Currency | None
    occurred_on: date | None
    merchant_display_name: Label | None = None
    source_name: Label | None = None
    payment_method_id: UUID | None = None
    payment_method_hint: Label | None = None
    notes: str | None = Field(default=None, max_length=4000)


class AllocationCandidate(_ExtractionModel):
    category_id: UUID | None
    category_name: Label
    amount: Amount
    confidence: Confidence
    rationale_code: RationaleCode | None = None


class ProposedItem(_ExtractionModel):
    description: str = Field(min_length=1, max_length=1024)
    display_name: ItemName | None = None
    concept_key: ConceptKey | None = None
    rationale_code: Literal["category_preference"] | None = None
    quantity: Amount | None = None
    unit_price: Amount | None = None
    total_amount: Amount | None = None
    category_id: UUID | None = None
    confidence: Confidence
    sources: list[ExtractedItemSource] = Field(default_factory=list, max_length=20)


class SemanticProposal(_ExtractionModel):
    transaction: TransactionCandidate
    allocations: list[AllocationCandidate] = Field(max_length=100)
    items: list[ProposedItem] = Field(default_factory=list, max_length=500)
    candidate_reimbursement_group_ids: list[UUID] = Field(
        default_factory=list, max_length=100
    )
    overall_confidence: Confidence | None = None
    needs_review: bool
    review_reasons: list[ReviewReason] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def unknown_requires_review(self) -> Self:
        transaction = self.transaction
        if not self.needs_review and any(
            value is None
            for value in (
                transaction.amount,
                transaction.occurred_on,
                transaction.currency,
                transaction.direction,
                transaction.transaction_kind,
            )
        ):
            raise ValueError("Unknown semantic facts require review")
        return self


class ContextCategory(_ExtractionModel):
    id: UUID
    name: Label
    # Shadow eligibility metadata must not change the authoritative Gemini prompt.
    direction_scope: Literal["inflow", "outflow", "both"] = Field(
        default="both", exclude=True
    )


class ContextPaymentMethod(_ExtractionModel):
    id: UUID
    label: Label


class MerchantHistoryEntry(_ExtractionModel):
    occurred_on: date
    direction: Direction
    transaction_kind: Kind
    payment_method_id: UUID | None
    allocation_category_ids: list[UUID | None] = Field(max_length=100)


MAX_CONTEXT_MAPPINGS = 20
MAX_CONTEXT_PROFILE = 5
MAX_CONTEXT_PREFERENCES = 20
MAX_PERSONAL_CONTEXT_CHARS = 16384


class ContextItemMapping(_ExtractionModel):
    descriptor: str = Field(min_length=1, max_length=256)
    category_id: UUID
    observation_count: int = Field(ge=1)
    confidence: Confidence


class ContextMerchantCategory(_ExtractionModel):
    category_id: UUID
    category_name: Label
    share: Confidence


class ContextPreference(_ExtractionModel):
    concept_key: ConceptKey
    category_id: UUID
    source: Literal["user", "learned"]


class PersonalizationContext(_ExtractionModel):
    item_mappings: list[ContextItemMapping] = Field(
        default_factory=list, max_length=MAX_CONTEXT_MAPPINGS
    )
    merchant_profile: list[ContextMerchantCategory] = Field(
        default_factory=list, max_length=MAX_CONTEXT_PROFILE
    )
    preferences: list[ContextPreference] = Field(
        default_factory=list, max_length=MAX_CONTEXT_PREFERENCES
    )

    @model_validator(mode="after")
    def bounded_characters(self) -> Self:
        if len(self.model_dump_json()) > MAX_PERSONAL_CONTEXT_CHARS:
            raise ValueError("Personalization context too large")
        return self


class PersonalizationSources(_ExtractionModel):
    item_mappings: int = Field(default=0, ge=0, le=MAX_CONTEXT_MAPPINGS)
    merchant_profile: int = Field(default=0, ge=0, le=MAX_CONTEXT_PROFILE)
    user_preferences: int = Field(default=0, ge=0, le=MAX_CONTEXT_PREFERENCES)
    learned_preferences: int = Field(default=0, ge=0, le=MAX_CONTEXT_PREFERENCES)


class InterpretationContext(_ExtractionModel):
    today: date
    ledger_timezone: Annotated[
        str, Field(min_length=1, max_length=64), AfterValidator(_timezone)
    ]
    ledger_default_currency: Currency
    categories: list[ContextCategory] = Field(default_factory=list, max_length=500)
    payment_methods: list[ContextPaymentMethod] = Field(
        default_factory=list, max_length=100
    )
    categories_truncated: bool = False
    payment_methods_truncated: bool = False
    merchant_history: list[MerchantHistoryEntry] = Field(
        default_factory=list, max_length=10
    )

    personalization: PersonalizationContext = Field(
        default_factory=PersonalizationContext
    )


TokenCount = Annotated[int, Field(ge=0, le=2_147_483_647)]


class SemanticUsage(_ExtractionModel):
    prompt_tokens: TokenCount | None = None
    output_tokens: TokenCount | None = None
    thinking_tokens: TokenCount | None = None


@dataclass(frozen=True)
class SemanticResult:
    raw_output: JsonValue = field(repr=False)
    proposal: SemanticProposal = field(repr=False)
    usage: SemanticUsage = field(default_factory=SemanticUsage, repr=False)
    prompt_version: str | None = None
    personalization_sources: PersonalizationSources = field(
        default_factory=PersonalizationSources, repr=False
    )


class SemanticModelProvider(Protocol):
    @property
    def provider(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def interpret(
        self,
        *,
        extraction: DocumentExtraction | None,
        context: InterpretationContext,
        raw_user_input: str | None = None,
    ) -> SemanticProposal | SemanticResult: ...
