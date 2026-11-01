"""Short, authorized publication of text-only proposals after interpretation."""

from datetime import date

from pydantic import field_validator
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess
from app.category_preferences.application import prepare_preferred_proposal
from app.evidence.state import lock_evidence_membership
from app.extraction.contracts import _ExtractionModel
from app.models import TransactionProposal
from app.proposals.semantic import SemanticError, validate_semantic_result
from app.proposals.semantic_contracts import (
    RawUserInput,
    SemanticModelProvider,
    SemanticResult,
)
from app.proposals.service import (
    ProposalView,
    get_proposal_for_ledger,
    load_proposal_references,
)
from app.transactions.service import transaction_resource


class TextProposalCreate(_ExtractionModel):
    text: RawUserInput

    @field_validator("text")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Invalid text")
        value.encode("utf-8")
        return value


def persist_text_proposal(
    *,
    session: Session,
    access: LedgerAccess,
    text: str,
    result: SemanticResult,
    provider: SemanticModelProvider,
    today: date,
) -> ProposalView:
    checked = validate_semantic_result(result)
    provider_name, model_name = provider.provider, provider.model_name
    if any(
        not isinstance(value, str) or not value.strip() or len(value) > limit
        for value, limit in ((provider_name, 100), (model_name, 150))
    ):
        raise SemanticError
    with transaction_resource(session=session, mode="write"):
        lock_evidence_membership(session, access)
        refs, _ = load_proposal_references(session=session, access=access)
        candidate = prepare_preferred_proposal(
            connection=session.connection(),
            access=access,
            proposal=checked.proposal,
            extraction=None,
            refs=refs,
            today=today,
        )
        row = TransactionProposal(
            ledger_id=access.ledger_id,
            origin="natural_language",
            raw_user_input=text,
            evidence_bundle_id=None,
            document_extraction_id=None,
            semantic_provider=provider_name,
            semantic_model=model_name,
            prompt_version=checked.prompt_version,
            prompt_tokens=checked.usage.prompt_tokens,
            output_tokens=checked.usage.output_tokens,
            thinking_tokens=checked.usage.thinking_tokens,
            raw_model_output={
                "response": checked.raw_output,
                "personalization_sources": checked.personalization_sources.model_dump(),
            },
            normalized_candidate=candidate.model_dump(mode="json"),
            overall_confidence=candidate.overall_confidence,
            requires_review=True,
            status="pending",
        )
        session.add(row)
        session.flush()
        view = get_proposal_for_ledger(
            session=session, access=access, proposal_id=row.id
        )
    return view
