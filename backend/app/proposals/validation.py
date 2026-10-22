"""Pure, deterministic normalization; fresh ledger references are caller-owned."""

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Context, Decimal, localcontext
from uuid import UUID

from pydantic import ValidationError

from app.categories.contracts import DirectionScope
from app.extraction.contracts import DocumentExtraction
from app.proposals.semantic_contracts import (
    AllocationCandidate,
    ContextPaymentMethod,
    ReviewReason,
    SemanticProposal,
    TransactionCandidate,
)
from app.transactions.allocations_contracts import (
    require_allocation_total,
    sum_allocation_amounts,
    validate_allocation_amount,
)
from app.transactions.contracts import Direction, validate_direction_kind

type ValidatedProposal = SemanticProposal


@dataclass(frozen=True)
class ProposalReferences:
    category_scopes: Mapping[UUID, DirectionScope] = field(repr=False)
    unclassified_id: UUID | None = field(repr=False)
    payment_methods: tuple[ContextPaymentMethod, ...] = field(repr=False)


def payment_method_key(label: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


def _validated_category_id(
    key: UUID | None,
    direction: Direction | None,
    refs: ProposalReferences,
    reasons: list[ReviewReason],
) -> UUID | None:
    if key is None or key == refs.unclassified_id:
        return None
    scope = refs.category_scopes.get(key)
    if scope is None:
        reasons.append("unknown_category")
        return None
    if direction is not None and scope not in (direction, "both"):
        reasons.append("category_direction_mismatch")
        return None
    return key


def _unclassified(amount: Decimal) -> list[AllocationCandidate]:
    if amount == 0:
        return []
    return [
        AllocationCandidate(
            category_id=None,
            category_name="Unclassified",
            amount=amount,
            confidence=Decimal(0),
            rationale_code="unclassified",
        )
    ]


def _allocations(
    proposal: SemanticProposal, refs: ProposalReferences, reasons: list[ReviewReason]
) -> list[AllocationCandidate]:
    amount = proposal.transaction.amount
    if amount is None:
        return []
    classified = []
    unclassified = []
    seen: set[UUID] = set()
    invalid = False
    for candidate in proposal.allocations:
        try:
            row = AllocationCandidate.model_validate(candidate)
            validate_allocation_amount(row.amount)
        except (ValidationError, ValueError):
            invalid = True
            continue
        key = row.category_id
        if key is not None and key != refs.unclassified_id:
            if key in seen:
                invalid = True
            seen.add(key)
        key = _validated_category_id(key, proposal.transaction.direction, refs, reasons)
        if key is None:
            unclassified.append(row.amount)
        else:
            classified.append(row)
    total = sum_allocation_amounts([row.amount for row in classified] + unclassified)
    if invalid or total > amount:
        reasons.append("allocation_mismatch")
        return _unclassified(amount)
    if total < amount:
        reasons.append("unallocated_remainder")
        with localcontext(Context(prec=19)):
            unclassified.append(amount - total)
    result = classified + _unclassified(sum_allocation_amounts(unclassified))
    if len(result) > 100:
        reasons.append("allocation_mismatch")
        result = _unclassified(amount)
    require_allocation_total(sum_allocation_amounts([r.amount for r in result]), amount)
    return result


def _check_extraction(
    proposal: SemanticProposal,
    extraction: DocumentExtraction,
    reasons: list[ReviewReason],
) -> None:
    transaction = proposal.transaction
    if extraction.total is not None:
        total = extraction.total.value
        if transaction.amount is not None and transaction.amount != total.amount:
            reasons.append("amount_differs_from_receipt")
        if transaction.currency is not None and transaction.currency != total.currency:
            reasons.append("currency_differs_from_receipt")
    target = extraction.subtotal or extraction.total
    if target is not None:
        for items in (extraction.items, proposal.items):
            amounts = [
                item.total_amount for item in items if item.total_amount is not None
            ]
            # Extraction allows 64-digit magnitudes/exponents, unlike proposal money.
            with localcontext(Context(prec=132)):
                if amounts and sum(amounts, start=Decimal(0)) != target.value.amount:
                    reasons.append("item_sum_mismatch")


def validate_proposal(
    proposal: SemanticProposal,
    *,
    extraction: DocumentExtraction | None,
    refs: ProposalReferences,
    today: date,
) -> ValidatedProposal:
    """Return reviewable balanced suggestions, never authorization to save money."""
    transaction = TransactionCandidate.model_validate(proposal.transaction)
    reasons = list(proposal.review_reasons)
    missing: tuple[tuple[object, ReviewReason], ...] = (
        (transaction.amount, "missing_total"),
        (transaction.occurred_on, "missing_date"),
        (transaction.currency, "missing_currency"),
        (transaction.direction, "missing_direction"),
        (transaction.transaction_kind, "missing_transaction_kind"),
    )
    reasons.extend(reason for value, reason in missing if value is None)
    if transaction.occurred_on is not None and transaction.occurred_on > today:
        reasons.append("future_date")
    if transaction.direction is not None and transaction.transaction_kind is not None:
        try:
            validate_direction_kind(
                direction=transaction.direction, kind=transaction.transaction_kind
            )
        except ValueError:
            reasons.append("direction_kind_conflict")
    allocations = _allocations(proposal, refs, reasons)
    if any(row.category_id is None for row in allocations):
        reasons.append("unclassified")
    items = []
    for item in proposal.items:
        key = _validated_category_id(
            item.category_id, transaction.direction, refs, reasons
        )
        if key != item.category_id:
            item = item.model_copy(update={"category_id": key})
        items.append(item)
    if extraction is not None:
        _check_extraction(proposal, extraction, reasons)
    if proposal.candidate_reimbursement_group_ids:
        reasons.append("unsupported_reimbursement")
    method_id = transaction.payment_method_id
    if method_id is not None and not any(
        m.id == method_id for m in refs.payment_methods
    ):
        transaction = transaction.model_copy(update={"payment_method_id": None})
        reasons.append("unknown_payment_method")
    hint = transaction.payment_method_hint
    if hint is not None and not any(
        payment_method_key(hint) == payment_method_key(method.label)
        for method in refs.payment_methods
    ):
        reasons.append("unknown_payment_method")
    return SemanticProposal.model_validate(
        {
            **proposal.model_dump(mode="python", warnings="error"),
            "transaction": transaction,
            "allocations": allocations,
            "items": items,
            "candidate_reimbursement_group_ids": [],
            "needs_review": True,
            "review_reasons": list(dict.fromkeys(reasons)),
        }
    )
