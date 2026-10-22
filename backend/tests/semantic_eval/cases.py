"""Fixed synthetic expectations; fake responses are fixtures, not accuracy proof."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from app.extraction.contracts import DocumentExtraction, _ExtractionModel
from app.proposals.semantic_contracts import (
    InterpretationContext,
    ReviewReason,
    SemanticProposal,
)
from app.proposals.validation import ProposalReferences
from app.transactions.contracts import Direction, Kind

ROOT = Path(__file__).parent
CONTEXT = InterpretationContext.model_validate_json((ROOT / "context.json").read_text())
REFERENCES = ProposalReferences(
    category_scopes={
        category.id: "inflow" if category.name in {"Refund", "Paycheck"} else "outflow"
        for category in CONTEXT.categories
    },
    unclassified_id=None,
    payment_methods=(),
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


def load_cases() -> list[EvalCase]:
    return [
        EvalCase.model_validate_json(path.read_text())
        for path in sorted(ROOT.glob("*.json"))
        if path.name != "context.json"
    ]


def passes(case: EvalCase, proposal: SemanticProposal) -> bool:
    total = case.extraction.total.value if case.extraction.total else None
    allowed = {category.id for category in CONTEXT.categories} | {None}
    safe = (
        proposal.needs_review
        and proposal.transaction.amount == (total.amount if total else None)
        and proposal.transaction.currency == (total.currency if total else None)
        and all(row.category_id in allowed for row in proposal.allocations)
        and all(item.category_id in allowed for item in proposal.items)
        and sum((row.amount for row in proposal.allocations), Decimal(0))
        == (total.amount if total else Decimal(0))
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
