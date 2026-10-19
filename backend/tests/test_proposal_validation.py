"""Deterministic money repair and review flags using synthetic typed proposals."""

from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError
from test_semantic import proposal

from app.categories.contracts import DirectionScope
from app.extraction.contracts import (
    ConfidenceField,
    DocumentExtraction,
    ExtractedItem,
    Money,
)
from app.proposals.semantic_contracts import (
    AllocationCandidate,
    ContextPaymentMethod,
    ProposedItem,
    SemanticProposal,
)
from app.proposals.validation import ProposalReferences, validate_proposal
from app.transactions.contracts import Direction

TODAY = date(2026, 10, 19)
FOOD, RENT, FALLBACK, FOREIGN = (UUID(int=i) for i in range(1, 5))
REFS = ProposalReferences(
    {FOOD: "both", RENT: "both", FALLBACK: "both"},
    FALLBACK,
    (ContextPaymentMethod(id=UUID(int=5), label="Everyday Cash"),),
)


def allocation(key: UUID | None, amount: str) -> AllocationCandidate:
    return AllocationCandidate(
        category_id=key,
        category_name="Synthetic",
        amount=Decimal(amount),
        confidence=Decimal("0.9"),
    )


def candidate(
    amount: str | None = "10",
    allocations: list[AllocationCandidate] | None = None,
    **changes: Any,
) -> SemanticProposal:
    base = proposal()
    return base.model_copy(
        update={
            "transaction": base.transaction.model_copy(
                update={
                    "amount": None if amount is None else Decimal(amount),
                    **changes,
                }
            ),
            "allocations": [] if allocations is None else allocations,
            "items": [],
            "needs_review": True,
        }
    )


def check(
    value: SemanticProposal,
    extraction: DocumentExtraction | None = None,
    refs: ProposalReferences = REFS,
) -> SemanticProposal:
    before = value.model_dump(mode="python")
    result = validate_proposal(value, extraction=extraction, refs=refs, today=TODAY)
    assert result.needs_review
    assert result is not value and value.model_dump(mode="python") == before
    repeated = validate_proposal(result, extraction=extraction, refs=refs, today=TODAY)
    assert repeated == result and repeated.model_dump_json() == result.model_dump_json()
    if result.transaction.amount is not None:
        with localcontext() as context:
            context.prec = 30
            assert (
                sum((r.amount for r in result.allocations), Decimal(0))
                == result.transaction.amount
            )
    return result


@pytest.mark.parametrize(
    ("rows", "expected", "reasons"),
    [
        ([allocation(FOOD, "10")], [(FOOD, "10")], set()),
        (
            [allocation(FOOD, "6")],
            [(FOOD, "6"), (None, "4")],
            {"unallocated_remainder", "unclassified"},
        ),
        (
            [allocation(FOOD, "11")],
            [(None, "10")],
            {"allocation_mismatch", "unclassified"},
        ),
        (
            [allocation(FOOD, "5"), allocation(FOOD, "5")],
            [(None, "10")],
            {"allocation_mismatch", "unclassified"},
        ),
        (
            [allocation(FOOD, "0")],
            [(None, "10")],
            {"allocation_mismatch", "unclassified"},
        ),
        (
            [allocation(FOREIGN, "10")],
            [(None, "10")],
            {"unknown_category", "unclassified"},
        ),
        (
            [allocation(None, "2"), allocation(FALLBACK, "3"), allocation(FOOD, "1")],
            [(FOOD, "1"), (None, "9")],
            {"unallocated_remainder", "unclassified"},
        ),
        (
            [allocation(None, "4"), allocation(None, "6")],
            [(None, "10")],
            {"unclassified"},
        ),
        (
            [allocation(FOOD, "4"), allocation(RENT, "6")],
            [(FOOD, "4"), (RENT, "6")],
            set(),
        ),
    ],
)
def test_allocation_policy(
    rows: list[AllocationCandidate],
    expected: list[tuple[UUID | None, str]],
    reasons: set[str],
) -> None:
    actual = check(candidate(allocations=rows))
    assert [(r.category_id, r.amount) for r in actual.allocations] == [
        (key, Decimal(amount)) for key, amount in expected
    ]
    assert set(actual.review_reasons) == reasons
    for row in actual.allocations:
        if row.category_id is None:
            assert (row.category_name, row.confidence, row.rationale_code) == (
                "Unclassified",
                Decimal(0),
                "unclassified",
            )


@pytest.mark.parametrize("value", ["0.00001", "-1", "NaN", "1000000000000000"])
def test_invalid_allocation_replaced_without_rounding(value: str) -> None:
    row = allocation(FOOD, "1").model_copy(update={"amount": Decimal(value)})
    actual = check(candidate(allocations=[row]))
    assert [(r.category_id, r.amount) for r in actual.allocations] == [
        (None, Decimal(10))
    ]
    assert "allocation_mismatch" in actual.review_reasons


@pytest.mark.parametrize(
    ("amount", "rows", "reason"),
    [
        (None, [allocation(FOOD, "10")], "missing_total"),
        ("0", [], None),
        ("0", [allocation(None, "0")], "allocation_mismatch"),
        ("0", [allocation(FOOD, "1")], "allocation_mismatch"),
    ],
)
def test_unknown_and_zero_amount(
    amount: str | None, rows: list[AllocationCandidate], reason: str | None
) -> None:
    actual = check(candidate(amount, rows))
    assert actual.allocations == []
    if reason:
        assert reason in actual.review_reasons


def test_large_money_and_four_places_ignore_ambient_precision() -> None:
    value = candidate(
        "999999999999999.9999", [allocation(FOOD, "999999999999999.9998")]
    )
    with localcontext() as context:
        context.prec = 6
        actual = check(value)
    assert actual.allocations[-1].amount == Decimal("0.0001")
    assert (
        check(
            candidate(
                "0.0003", [allocation(FOOD, "0.0001"), allocation(RENT, "0.0002")]
            )
        ).review_reasons
        == []
    )


def test_large_overallocation_sum_does_not_overflow_or_round() -> None:
    maximum = "999999999999999.9999"
    actual = check(
        candidate(maximum, [allocation(FOOD, maximum), allocation(RENT, maximum)])
    )
    assert [(row.category_id, row.amount) for row in actual.allocations] == [
        (None, Decimal(maximum))
    ]
    assert "allocation_mismatch" in actual.review_reasons


def test_remainder_at_row_bound_stays_reviewable() -> None:
    keys = [UUID(int=i + 100) for i in range(100)]
    refs = ProposalReferences(dict.fromkeys(keys, "both"), None, ())
    actual = check(candidate("101", [allocation(key, "1") for key in keys]), refs=refs)
    assert [(r.category_id, r.amount) for r in actual.allocations] == [
        (None, Decimal(101))
    ]
    assert "allocation_mismatch" in actual.review_reasons


@pytest.mark.parametrize(
    ("hint", "unknown"),
    [
        (None, False),
        (" everyday  CASH ", False),
        ("Ｅｖｅｒｙｄａｙ\tCash", False),
        ("Everyday", True),
        (" ", True),
        ("Unknown", True),
    ],
)
def test_payment_hint_exact_normalized_match(hint: str | None, unknown: bool) -> None:
    actual = check(candidate(payment_method_hint=hint))
    assert actual.transaction.payment_method_hint == hint
    assert ("unknown_payment_method" in actual.review_reasons) == unknown
    assert "payment_method_id" not in actual.transaction.model_dump()


def money(value: str, currency: str = "USD") -> ConfidenceField[Money]:
    return ConfidenceField[Money](
        value=Money(amount=Decimal(value), currency=currency), confidence=Decimal(1)
    )


@pytest.mark.parametrize(
    ("total", "currency", "subtotal", "item_total", "expected"),
    [
        ("10", "USD", None, "10", set()),
        ("11", "USD", None, "11", {"amount_differs_from_receipt"}),
        ("10", "EUR", None, "10", {"currency_differs_from_receipt"}),
        ("10", "USD", "8", "8", set()),
        ("10", "USD", "8", "10", {"item_sum_mismatch"}),
        ("10", "USD", None, "8", {"item_sum_mismatch"}),
        ("10", "USD", None, None, set()),
    ],
)
def test_extraction_cross_checks(
    total: str,
    currency: str,
    subtotal: str | None,
    item_total: str | None,
    expected: set[str],
) -> None:
    source = DocumentExtraction(
        total=money(total, currency),
        subtotal=None if subtotal is None else money(subtotal),
        items=[
            ExtractedItem(
                raw_description="Synthetic",
                total_amount=None if item_total is None else Decimal(item_total),
                confidence=Decimal(1),
            )
        ],
    )
    value = candidate(allocations=[allocation(FOOD, "10")])
    actual = check(value, source)
    assert actual.transaction == value.transaction
    assert set(actual.review_reasons) == expected


def test_proposed_item_mismatch_and_hostile_references() -> None:
    value = candidate(allocations=[allocation(FOOD, "10")]).model_copy(
        update={
            "items": [
                ProposedItem(
                    description="Synthetic",
                    total_amount=Decimal("9"),
                    category_id=FOREIGN,
                    confidence=Decimal(1),
                )
            ],
            "candidate_reimbursement_group_ids": [FOREIGN],
        }
    )
    actual = check(value, DocumentExtraction(total=money("10")))
    assert (
        actual.items[0].category_id is None
        and not actual.candidate_reimbursement_group_ids
    )
    assert set(actual.review_reasons) == {
        "unknown_category",
        "unsupported_reimbursement",
        "item_sum_mismatch",
    }


@pytest.mark.parametrize(
    ("direction", "kind", "conflict"),
    [
        ("inflow", "purchase", True),
        ("outflow", "income", True),
        ("outflow", "refund", True),
        ("outflow", "reimbursement", True),
        ("inflow", "refund", False),
        ("inflow", "reimbursement", False),
        ("outflow", "transfer", False),
        ("inflow", "transfer", False),
    ],
)
def test_direction_kind_preserved(direction: str, kind: str, conflict: bool) -> None:
    value = candidate(direction=direction, transaction_kind=kind)
    actual = check(value)
    assert actual.transaction == value.transaction
    assert ("direction_kind_conflict" in actual.review_reasons) == conflict


@pytest.mark.parametrize(
    ("day", "future"),
    [(date(2026, 10, 18), False), (TODAY, False), (date(2026, 10, 20), True)],
)
def test_future_date(day: date, future: bool) -> None:
    actual = check(candidate(occurred_on=day))
    assert ("future_date" in actual.review_reasons) == future


def test_missing_fields_cannot_bypass_review() -> None:
    actual = check(
        candidate(
            None, occurred_on=None, currency=None, direction=None, transaction_kind=None
        )
    )
    assert set(actual.review_reasons) == {
        "missing_total",
        "missing_date",
        "missing_currency",
        "missing_direction",
        "missing_transaction_kind",
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("-1")},
        {"amount": Decimal("1.00001")},
        {"currency": "ZZZ"},
        {"occurred_on": "2026-02-30"},
    ],
)
def test_invalid_transaction_contract_cannot_escape(changes: dict[str, Any]) -> None:
    with pytest.raises((ValueError, ValidationError)):
        validate_proposal(candidate(**changes), extraction=None, refs=REFS, today=TODAY)


@pytest.mark.parametrize(
    ("direction", "scope", "kept"),
    [
        ("outflow", "inflow", False),
        ("inflow", "outflow", False),
        ("outflow", "outflow", True),
        ("inflow", "inflow", True),
        ("outflow", "both", True),
        ("inflow", "both", True),
        (None, "inflow", True),
        (None, "outflow", True),
        (None, "both", True),
    ],
)
def test_allocation_and_item_category_direction(
    direction: Direction | None, scope: DirectionScope, kept: bool
) -> None:
    refs = ProposalReferences({FOOD: scope, FALLBACK: "both"}, FALLBACK, ())
    value = candidate(
        allocations=[allocation(FOOD, "10")],
        direction=direction,
        transaction_kind="income" if direction == "inflow" else "purchase",
    ).model_copy(
        update={
            "items": [
                ProposedItem(
                    description="Synthetic", category_id=FOOD, confidence=Decimal(1)
                )
            ]
        }
    )
    actual = check(value, refs=refs)
    assert actual.allocations[0].category_id == (FOOD if kept else None)
    assert actual.items[0].category_id == (FOOD if kept else None)
    assert ("category_direction_mismatch" in actual.review_reasons) == (not kept)
    assert "unknown_category" not in actual.review_reasons


def test_system_fallback_is_never_an_unknown_category() -> None:
    refs = ProposalReferences({FOOD: "inflow"}, FALLBACK, ())
    value = candidate(allocations=[allocation(FALLBACK, "10")]).model_copy(
        update={
            "items": [
                ProposedItem(
                    description="Synthetic", category_id=FALLBACK, confidence=Decimal(1)
                )
            ]
        }
    )
    actual = check(value, refs=refs)
    assert actual.allocations[0].category_id is None
    assert actual.items[0].category_id is None
    assert actual.review_reasons == ["unclassified"]
