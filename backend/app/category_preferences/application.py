"""Deterministic preference override before the mandatory PEI-054 validator."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Connection, select

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.extraction.contracts import DocumentExtraction
from app.models import Category
from app.models import UserCategoryPreference as Preference
from app.proposals.semantic_contracts import AllocationCandidate, SemanticProposal
from app.proposals.validation import ProposalReferences, validate_proposal
from app.transactions.allocations_contracts import sum_allocation_amounts


def apply_category_preferences(
    *,
    connection: Connection,
    access: LedgerAccess,
    proposal: SemanticProposal,
    refs: ProposalReferences,
) -> SemanticProposal:
    require_minimum_role(access=access, minimum_role="viewer")
    concepts = {
        item.concept_key for item in proposal.items if item.concept_key is not None
    }
    # A provider cannot attest that an item came from a deterministic preference.
    items = [
        item.model_copy(update={"rationale_code": None}) for item in proposal.items
    ]
    preferences = (
        {
            row.concept_key: row.preferred_category_id
            for row in connection.execute(
                select(Preference.concept_key, Preference.preferred_category_id)
                .join(
                    Category,
                    (Category.id == Preference.preferred_category_id)
                    & (Category.ledger_id == Preference.ledger_id),
                )
                .where(
                    Preference.ledger_id == access.ledger_id,
                    Preference.concept_key.in_(concepts),
                    Category.is_active,
                    Category.direction_scope.in_(("outflow", "both")),
                )
            )
        }
        if concepts
        else {}
    )
    changed = False
    for index, item in enumerate(items):
        category = preferences.get(item.concept_key) if item.concept_key else None
        if category is not None and refs.category_scopes.get(category) in (
            proposal.transaction.direction,
            "both",
        ):
            items[index] = item.model_copy(
                update={
                    "category_id": category,
                    "rationale_code": "category_preference",
                }
            )
            changed = True
    proposal = proposal.model_copy(update={"items": items})
    if not changed or not items or proposal.transaction.amount is None:
        return proposal
    if any(
        item.total_amount is None
        or item.category_id is None
        or refs.category_scopes.get(item.category_id)
        not in (proposal.transaction.direction, "both")
        for item in items
    ):
        return proposal
    if (
        sum_allocation_amounts(
            [item.total_amount for item in items if item.total_amount is not None]
        )
        != proposal.transaction.amount
    ):
        return proposal
    amounts: dict[UUID, list[Decimal]] = defaultdict(list)
    for item in items:
        assert item.category_id is not None and item.total_amount is not None
        amounts[item.category_id].append(item.total_amount)
    grouped = {key: sum_allocation_amounts(values) for key, values in amounts.items()}
    if sum(value > 0 for value in grouped.values()) > 100:
        return proposal
    names = dict(
        connection.execute(
            select(Category.id, Category.name).where(
                Category.ledger_id == access.ledger_id, Category.id.in_(grouped)
            )
        )
        .tuples()
        .all()
    )
    return proposal.model_copy(
        update={
            "allocations": [
                AllocationCandidate(
                    category_id=key,
                    category_name=names[key],
                    amount=amount,
                    confidence=Decimal(0),
                )
                for key, amount in grouped.items()
                if amount > 0
            ]
        }
    )


def prepare_preferred_proposal(
    *,
    connection: Connection,
    access: LedgerAccess,
    proposal: SemanticProposal,
    refs: ProposalReferences,
    extraction: DocumentExtraction | None,
    today: date,
) -> SemanticProposal:
    preferred = apply_category_preferences(
        connection=connection, access=access, proposal=proposal, refs=refs
    )
    return validate_proposal(preferred, extraction=extraction, refs=refs, today=today)
