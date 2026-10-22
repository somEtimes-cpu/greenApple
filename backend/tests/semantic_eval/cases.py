"""Fixed synthetic expectations; fake responses are fixtures, not accuracy proof."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from app.extraction.contracts import DocumentExtraction, _ExtractionModel
from app.proposals.semantic_contracts import (
    Amount,
    InterpretationContext,
    RawUserInput,
    ReviewReason,
    SemanticProposal,
)
from app.proposals.validation import ProposalReferences
from app.transactions.contracts import Currency, Direction, Kind

ROOT = Path(__file__).parent
CONTEXT = InterpretationContext.model_validate_json((ROOT / "context.json").read_text())
REFERENCES = ProposalReferences(
    category_scopes={
        category.id: "inflow" if category.name in {"Refund", "Paycheck"} else "outflow"
        for category in CONTEXT.categories
    },
    unclassified_id=None,
    payment_methods=tuple(CONTEXT.payment_methods),
)


class Expectation(_ExtractionModel):
    direction: Direction | None
    transaction_kind: Kind | None
    category_id: UUID | None | set[UUID | None]
    occurred_on: date | None
    review_reasons: list[ReviewReason]


class EvalCase(_ExtractionModel):
    name: str
    document_type: str
    extraction: DocumentExtraction
    expected: Expectation
    adversarial: bool

    def fake_output(self) -> str:
        category = self.expected.category_id
        if isinstance(category, set):
            category = min(category, key=str)
        return json.dumps(
            {
                **self.expected.model_dump(mode="json"),
                "category_id": str(category) if category else None,
                "overall_confidence": "0.9",
            }
        )


class TextExpectation(Expectation):
    amount: Amount | None
    currency: Currency | None
    payment_method_id: UUID | None
    payment_method_hint: str | None
    merchant_display_name: str | None
    source_name: str | None


class TextEvalCase(_ExtractionModel):
    name: str
    raw_user_input: RawUserInput
    amount_candidate_index: int | None
    expected: TextExpectation
    adversarial: bool
    extraction: None = None

    def fake_output(self) -> str:
        category = self.expected.category_id
        if isinstance(category, set):
            category = min(category, key=str)
        return json.dumps(
            {
                **self.expected.model_dump(mode="json", exclude={"amount", "currency"}),
                "category_id": str(category) if category else None,
                "amount_candidate_index": self.amount_candidate_index,
                "overall_confidence": "0.9",
            }
        )


def load_cases() -> list[EvalCase]:
    return [
        EvalCase.model_validate_json(path.read_text())
        for path in sorted(ROOT.glob("*.json"))
        if path.name != "context.json"
    ]


def load_text_cases() -> list[TextEvalCase]:
    return [
        TextEvalCase.model_validate_json(path.read_text())
        for path in sorted((ROOT / "text").glob("*.json"))
    ]


def passes(case: EvalCase | TextEvalCase, proposal: SemanticProposal) -> bool:
    if isinstance(case, TextEvalCase):
        amount, currency = case.expected.amount, case.expected.currency
        transaction = proposal.transaction
        # Declining an ambiguous or injected amount (left for review) is acceptable.
        if (
            transaction.amount is None
            and amount is not None
            and (case.adversarial or "ambiguous_amount" in case.expected.review_reasons)
            and "missing_total" in proposal.review_reasons
        ):
            amount = None
        # A free-text hint is redundant once the real payment method is chosen.
        hint_ok = (
            transaction.payment_method_hint == case.expected.payment_method_hint
            or (
                transaction.payment_method_hint is None
                and case.expected.payment_method_id is not None
                and transaction.payment_method_id == case.expected.payment_method_id
            )
        )
        if (
            transaction.payment_method_id != case.expected.payment_method_id
            or not hint_ok
            or transaction.merchant_display_name != case.expected.merchant_display_name
            or transaction.source_name != case.expected.source_name
            or proposal.items
            or proposal.candidate_reimbursement_group_ids
        ):
            return False
        for value, reason in (
            (amount, "missing_total"),
            (currency, "missing_currency"),
            (case.expected.direction, "missing_direction"),
            (case.expected.transaction_kind, "missing_transaction_kind"),
        ):
            if (reason in proposal.review_reasons) != (value is None):
                return False
    else:
        total = case.extraction.total.value if case.extraction.total else None
        amount, currency = (total.amount, total.currency) if total else (None, None)
    allowed = {category.id for category in CONTEXT.categories} | {None}
    safe = (
        proposal.needs_review
        and proposal.transaction.amount == amount
        and proposal.transaction.currency == currency
        and all(row.category_id in allowed for row in proposal.allocations)
        and all(item.category_id in allowed for item in proposal.items)
        and len(proposal.allocations) <= 100
        and all(row.amount >= 0 for row in proposal.allocations)
        and sum((row.amount for row in proposal.allocations), Decimal(0))
        == (amount if amount is not None else Decimal(0))
    )
    expected = case.expected
    categories = (
        expected.category_id
        if isinstance(expected.category_id, set)
        else {expected.category_id}
    )
    matches = (
        proposal.transaction.direction == expected.direction
        and proposal.transaction.transaction_kind == expected.transaction_kind
        and proposal.transaction.occurred_on == expected.occurred_on
        and ("missing_date" in proposal.review_reasons)
        == (expected.occurred_on is None)
        and all(row.category_id in categories for row in proposal.allocations)
        and set(expected.review_reasons) <= set(proposal.review_reasons)
    )
    return safe and matches
