"""Deterministic signals; scores rank hints and are not calibrated probabilities."""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any

from app.merchants.service import normalize_merchant_name
from app.suggestions.contracts import Reason, TransactionSuggestion

WEIGHTS: dict[Reason, Decimal] = {
    "same_merchant": Decimal(".50"),
    "similar_merchant": Decimal(".30"),
    "same_payment_method": Decimal(".20"),
    "exact_amount": Decimal(".10"),
    "exact_item_total": Decimal(".10"),
    "recent_purchase": Decimal(".05"),
    "exact_difference": Decimal(".60"),
    "similar_payer": Decimal(".25"),
    "after_submission": Decimal(".10"),
    "open_claim": Decimal(".05"),
    "usual_reimbursable_merchant": Decimal(".35"),
    "usual_reimbursable_category": Decimal(".25"),
    "expenses_total": Decimal(".10"),
}


def score(reasons: Sequence[Reason]) -> Decimal:
    return min(Decimal(1), sum((WEIGHTS[reason] for reason in reasons), Decimal(0)))


def similar_name(left: str | None, right: str | None) -> bool:
    a, b = normalize_merchant_name(left), normalize_merchant_name(right)
    if not a or not b:
        return False
    matched = sum(
        block.size
        for block in SequenceMatcher(None, a[:255], b[:255]).get_matching_blocks()
    )
    return matched * 10 >= (len(a[:255]) + len(b[:255])) * 4


def similar_payer(source: str | None, name: str, description: str | None) -> bool:
    payer = set((normalize_merchant_name(source) or "").split())
    claim = set(
        (normalize_merchant_name(name + " " + (description or "")[:512]) or "").split()
    )
    payer = {word for word in payer if len(word) >= 3}
    return bool(payer) and len(payer & claim) * 2 >= len(payer)


def refund_reasons(
    source: Mapping[Any, Any], target: Mapping[Any, Any], *, exact_item: bool
) -> list[Reason]:
    reasons: list[Reason] = []
    if (
        source["merchant_id"] is not None
        and source["merchant_id"] == target["merchant_id"]
    ):
        reasons.append("same_merchant")
    elif similar_name(
        source["merchant_display_name"] or source["source_name"],
        target["merchant_display_name"],
    ):
        reasons.append("similar_merchant")
    if (
        source["payment_method_id"] is not None
        and source["payment_method_id"] == target["payment_method_id"]
    ):
        reasons.append("same_payment_method")
    # Date/amount are common coincidences: identity evidence is the eligibility gate.
    if not reasons:
        return []
    if source["amount"] == target["amount"]:
        reasons.append("exact_amount")
    elif exact_item:
        reasons.append("exact_item_total")
    if (source["occurred_on"] - target["occurred_on"]).days <= 30:
        reasons.append("recent_purchase")
    return reasons


def group_reasons(
    *,
    amount: Decimal,
    remaining: Decimal,
    source: str | None,
    name: str,
    description: str | None,
    occurred_on: date,
    submitted_on: date | None,
    status: str,
) -> list[Reason]:
    if remaining <= 0:
        return []
    reasons: list[Reason] = []
    if amount == remaining:
        reasons.append("exact_difference")
    if similar_payer(source, name, description):
        reasons.append("similar_payer")
    if not reasons:
        return []
    if submitted_on is not None and occurred_on >= submitted_on:
        reasons.append("after_submission")
    if status == "open":
        reasons.append("open_claim")
    return reasons


def forgotten_set(
    candidates: Sequence[TransactionSuggestion], amount: Decimal
) -> list[TransactionSuggestion]:
    # shortcut: 20 choose ≤5; widen only with measured recall needs.
    pool = sorted(
        candidates,
        key=lambda row: (
            -row.score,
            -row.counterpart.occurred_on.toordinal(),
            str(row.candidate_id),
        ),
    )[:20]
    for size in range(1, min(5, len(pool)) + 1):
        for subset in combinations(pool, size):
            if (
                sum((Decimal(row.counterpart.amount) for row in subset), Decimal(0))
                == amount
            ):
                return list(subset)
    return []
