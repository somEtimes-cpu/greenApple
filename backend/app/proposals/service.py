"""Authorized proposal publication, private reads, and explicit reviewed actions."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.categories.defaults import SYSTEM_FALLBACK
from app.category_preferences.application import prepare_preferred_proposal
from app.category_preferences.service import lock_preference_ledger
from app.corrections.service import (
    canonical_transaction,
    diff_corrections,
    record_corrections,
    unclassified_category_id,
)
from app.evidence.state import (
    EvidenceTransitionConflict,
    lock_bundle,
    lock_evidence_membership,
    transition_bundle,
)
from app.extraction.contracts import Confidence, DocumentExtraction, _ExtractionModel
from app.jobs.decision_shadow import enqueue_shadow
from app.models import (
    Category,
    DocumentExtractionRecord,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S
from app.proposals.context import build_interpretation_context
from app.proposals.contracts import ConfirmedProposalItem
from app.proposals.items import save_proposal_items
from app.proposals.semantic import (
    SemanticError,
    SemanticResult,
    interpret,
    validate_semantic_result,
)
from app.proposals.semantic_contracts import (
    ContextPaymentMethod,
    SemanticModelProvider,
    SemanticProposal,
)
from app.proposals.validation import ProposalReferences
from app.transactions.allocations_contracts import AllocationCategoryNotFound
from app.transactions.contracts import (
    InvalidTransactionRequest,
    TransactionCreate,
    TransactionDetail,
    TransactionPaymentMethodNotFound,
)
from app.transactions.items import confirm_items_in_transaction, list_transaction_items
from app.transactions.service import (
    change_transaction_evidence_in_transaction,
    create_transaction_in_transaction,
    get_transaction,
    transaction_resource,
)


class ProposalNotFound(Exception):
    """Missing from the authorized ledger."""


class ProposalStateConflict(Exception):
    """The requested action is incompatible with the proposal or bundle state."""


class ProposalView(_ExtractionModel):
    id: UUID
    evidence_bundle_id: UUID | None
    origin: Literal["evidence", "natural_language", "manual_assist"]
    status: Literal["pending", "accepted", "rejected", "superseded"]
    requires_review: bool
    overall_confidence: Confidence | None
    created_at: datetime
    candidate: SemanticProposal


def load_proposal_references(
    *, session: Session, access: LedgerAccess
) -> tuple[ProposalReferences, str]:
    """Read complete active metadata, never truncated model context or history."""
    require_minimum_role(access=access, minimum_role="viewer")
    timezone = session.scalar(
        select(Ledger.timezone)
        .join(LedgerMembership, LedgerMembership.ledger_id == Ledger.id)
        .where(
            Ledger.id == access.ledger_id, LedgerMembership.user_id == access.user_id
        )
    )
    if timezone is None:
        raise LedgerNotFound
    categories = session.execute(
        select(
            Category.id, Category.name, Category.is_system, Category.direction_scope
        ).where(Category.ledger_id == access.ledger_id, Category.is_active)
    ).all()
    methods = session.execute(
        select(
            PaymentMethod.id,
            func.coalesce(
                PaymentMethod.nickname, PaymentMethod.network, PaymentMethod.type
            ).label("label"),
        ).where(PaymentMethod.ledger_id == access.ledger_id, PaymentMethod.active)
    )
    return ProposalReferences(
        category_scopes={row.id: row.direction_scope for row in categories},
        unclassified_id=next(
            (r.id for r in categories if r.is_system and r.name == SYSTEM_FALLBACK[0]),
            None,
        ),
        payment_methods=tuple(
            ContextPaymentMethod(id=r.id, label=r.label) for r in methods
        ),
    ), timezone


def get_proposal_for_ledger(
    *, session: Session, access: LedgerAccess, proposal_id: UUID
) -> ProposalView:
    require_minimum_role(access=access, minimum_role="viewer")
    # Do not even load raw model/user output for HTTP reads.
    row = session.execute(
        select(
            TransactionProposal.id,
            TransactionProposal.evidence_bundle_id,
            TransactionProposal.origin,
            TransactionProposal.status,
            TransactionProposal.requires_review,
            TransactionProposal.overall_confidence,
            TransactionProposal.created_at,
            TransactionProposal.normalized_candidate,
        ).where(
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.id == proposal_id,
        )
    ).one_or_none()
    if row is None:
        raise ProposalNotFound
    return ProposalView(
        **{
            key: value
            for key, value in row._mapping.items()
            if key != "normalized_candidate"
        },
        candidate=SemanticProposal.model_validate_json(
            json.dumps(row.normalized_candidate)
        ),
    )


def _lock_proposal(
    *, session: Session, access: LedgerAccess, proposal_id: UUID
) -> tuple[str, UUID | None]:
    lock_evidence_membership(session, access)
    bundle_id = session.scalar(
        select(TransactionProposal.evidence_bundle_id).where(
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.id == proposal_id,
        )
    )
    # Publication locks bundle before superseding proposals; use the same order.
    if bundle_id is not None:
        lock_bundle(session, access, bundle_id)
    row = session.execute(
        select(TransactionProposal.status, TransactionProposal.evidence_bundle_id)
        .where(
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.id == proposal_id,
        )
        .with_for_update()
    ).one_or_none()
    if row is None:
        raise ProposalNotFound
    if row.evidence_bundle_id != bundle_id:
        raise ProposalStateConflict
    return row.status, bundle_id


def accept_proposal(
    *,
    session: Session,
    access: LedgerAccess,
    proposal_id: UUID,
    data: TransactionCreate,
    items: Sequence[ConfirmedProposalItem] = (),
) -> tuple[TransactionDetail, bool]:
    """Return transaction detail and whether created, only after acknowledged commit."""
    if len(items) > 500:
        raise InvalidTransactionRequest
    try:
        items = [
            ConfirmedProposalItem.model_validate(item.model_dump()) for item in items
        ]
    except (ValidationError, AttributeError, TypeError):
        raise InvalidTransactionRequest from None
    with transaction_resource(session=session, mode="write") as connection:
        lock_preference_ledger(connection, access)
        status, bundle_id = _lock_proposal(
            session=session, access=access, proposal_id=proposal_id
        )
        if status == "accepted":
            transaction_id = session.scalar(
                select(Transaction.id).where(
                    Transaction.ledger_id == access.ledger_id,
                    Transaction.created_from_proposal_id == proposal_id,
                )
            )
            if transaction_id is None:
                raise ProposalStateConflict

        elif status == "pending":
            proposal = session.execute(
                select(
                    TransactionProposal.normalized_candidate,
                    TransactionProposal.origin,
                    TransactionProposal.semantic_provider,
                    TransactionProposal.semantic_model,
                    TransactionProposal.prompt_version,
                ).where(
                    TransactionProposal.ledger_id == access.ledger_id,
                    TransactionProposal.id == proposal_id,
                )
            ).one()
            candidate = SemanticProposal.model_validate_json(
                json.dumps(proposal.normalized_candidate)
            )
            if len({item.item_order for item in items}) != len(items) or any(
                item.item_order >= len(candidate.items) for item in items
            ):
                raise InvalidTransactionRequest
            try:
                result = create_transaction_in_transaction(
                    connection=connection,
                    access=access,
                    data=data,
                    created_from_proposal_id=proposal_id,
                )
            except (AllocationCategoryNotFound, TransactionPaymentMethodNotFound):
                raise InvalidTransactionRequest from None
            item_ids = save_proposal_items(
                connection=connection,
                access=access,
                transaction_id=result.id,
                bundle_id=bundle_id,
                items=candidate.items,
            )
            confirm_items_in_transaction(
                connection=connection,
                access=access,
                transaction_id=result.id,
                merchant_id=connection.scalar(
                    select(Transaction.merchant_id).where(
                        Transaction.ledger_id == access.ledger_id,
                        Transaction.id == result.id,
                    )
                ),
                confirmations={
                    item_ids[item.item_order]: item.category_id for item in items
                },
            )
            result = result.model_copy(
                update={
                    "items": list_transaction_items(
                        connection=connection, access=access, transaction_id=result.id
                    )
                }
            )
            unclassified_id = unclassified_category_id(
                connection=connection, access=access
            )
            record_corrections(
                connection=connection,
                access=access,
                entity_id=result.id,
                changes=diff_corrections(
                    canonical_transaction(
                        candidate.transaction,
                        allocations=candidate.allocations,
                        unclassified_id=unclassified_id,
                    ),
                    canonical_transaction(
                        result,
                        allocations=result.allocations,
                        unclassified_id=unclassified_id,
                    ),
                ),
                context={
                    "proposal_id": str(proposal_id),
                    "source": "evidence" if proposal.origin == "evidence" else "text",
                    "semantic_provider": proposal.semantic_provider,
                    "semantic_model": proposal.semantic_model,
                    "prompt_version": proposal.prompt_version,
                },
            )
            if bundle_id is not None:
                change_transaction_evidence_in_transaction(
                    session=session,
                    access=access,
                    transaction_id=result.id,
                    bundle_id=bundle_id,
                    attach=True,
                )
                bundle = lock_bundle(session, access, bundle_id)
                transition_bundle(
                    session=session,
                    access=access,
                    bundle_id=bundle_id,
                    expected=S.REVIEW_REQUIRED,
                    target=S.SAVED,
                    run_id=bundle.processing_run_id,
                )
            session.execute(
                update(TransactionProposal)
                .where(
                    TransactionProposal.ledger_id == access.ledger_id,
                    TransactionProposal.id == proposal_id,
                )
                .values(status="accepted", accepted_at=func.now())
            )
        else:
            raise ProposalStateConflict
    if status == "accepted":
        assert transaction_id is not None
        # Replay has only an ID; retain the separate coherent detail snapshot.
        result = get_transaction(
            session=session, access=access, transaction_id=transaction_id
        )
    return result, status == "pending"


def reject_proposal(
    *, session: Session, access: LedgerAccess, proposal_id: UUID
) -> ProposalView:
    with transaction_resource(session=session, mode="write"):
        status, _ = _lock_proposal(
            session=session, access=access, proposal_id=proposal_id
        )
        if status == "pending":
            session.execute(
                update(TransactionProposal)
                .where(
                    TransactionProposal.ledger_id == access.ledger_id,
                    TransactionProposal.id == proposal_id,
                )
                .values(status="rejected", rejected_at=func.now())
            )
        elif status != "rejected":
            raise ProposalStateConflict
        result = get_proposal_for_ledger(
            session=session, access=access, proposal_id=proposal_id
        )
    return result


def persist_proposal(
    *,
    session: Session,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    extraction_id: UUID,
    provider: SemanticModelProvider,
    result: SemanticResult,
) -> UUID:
    """Caller owns a short transaction; publication and completion are atomic."""
    checked = validate_semantic_result(result)
    provider_name, model_name = provider.provider, provider.model_name
    if any(
        not isinstance(value, str) or not value.strip() or len(value) > limit
        for value, limit in ((provider_name, 100), (model_name, 150))
    ):
        raise SemanticError
    bundle = lock_bundle(session, access, bundle_id)
    if bundle.processing_run_id != run_id:
        raise EvidenceTransitionConflict
    extraction = session.scalar(
        select(DocumentExtractionRecord.normalized_output).where(
            DocumentExtractionRecord.ledger_id == access.ledger_id,
            DocumentExtractionRecord.evidence_bundle_id == bundle_id,
            DocumentExtractionRecord.processing_run_id == run_id,
            DocumentExtractionRecord.id == extraction_id,
        )
    )
    if extraction is None:
        raise EvidenceTransitionConflict
    if bundle.status == S.REVIEW_REQUIRED:
        existing = session.scalar(
            select(TransactionProposal.id).where(
                TransactionProposal.ledger_id == access.ledger_id,
                TransactionProposal.evidence_bundle_id == bundle_id,
                TransactionProposal.document_extraction_id == extraction_id,
                TransactionProposal.status == "pending",
            )
        )
        if existing is not None:
            return existing
    if bundle.status != S.INTERPRETING:
        raise EvidenceTransitionConflict
    refs, timezone = load_proposal_references(session=session, access=access)
    try:
        candidate = prepare_preferred_proposal(
            connection=session.connection(),
            access=access,
            proposal=checked.proposal,
            extraction=DocumentExtraction.model_validate(extraction),
            refs=refs,
            today=datetime.now(UTC).astimezone(ZoneInfo(timezone)).date(),
        )
    except Exception:
        raise SemanticError from None
    session.execute(
        update(TransactionProposal)
        .where(
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.evidence_bundle_id == bundle_id,
            TransactionProposal.status == "pending",
        )
        .values(status="superseded")
    )
    row = TransactionProposal(
        ledger_id=access.ledger_id,
        evidence_bundle_id=bundle_id,
        document_extraction_id=extraction_id,
        origin="evidence",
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
    transition_bundle(
        session=session,
        access=access,
        bundle_id=bundle_id,
        expected=S.INTERPRETING,
        target=S.REVIEW_REQUIRED,
        run_id=run_id,
    )
    return row.id


async def interpret_evidence_bundle(
    *,
    engine: Engine,
    access: LedgerAccess,
    bundle_id: UUID,
    run_id: UUID,
    provider: SemanticModelProvider,
) -> None:
    with Session(engine) as session, session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if bundle.processing_run_id != run_id:
            raise EvidenceTransitionConflict
        if bundle.status == S.REVIEW_REQUIRED:
            return
        if bundle.status not in {S.EXTRACTING, S.INTERPRETING}:
            raise EvidenceTransitionConflict
        row = session.scalar(
            select(DocumentExtractionRecord).where(
                DocumentExtractionRecord.ledger_id == access.ledger_id,
                DocumentExtractionRecord.evidence_bundle_id == bundle_id,
                DocumentExtractionRecord.processing_run_id == run_id,
            )
        )
        if row is None:
            raise EvidenceTransitionConflict
        extraction_id, payload = row.id, row.normalized_output
        if bundle.status == S.EXTRACTING:
            transition_bundle(
                session=session,
                access=access,
                bundle_id=bundle_id,
                expected=S.EXTRACTING,
                target=S.INTERPRETING,
                run_id=run_id,
            )
    try:
        extraction = DocumentExtraction.model_validate(payload)
        with Session(engine) as session:
            context = build_interpretation_context(
                session,
                access=access,
                now=datetime.now(UTC),
                merchant_hint=extraction.merchant_raw.value
                if extraction.merchant_raw
                else None,
                item_descriptions=[item.raw_description for item in extraction.items],
            )
        result = await interpret(provider, extraction=extraction, context=context)
    except ValidationError:
        raise SemanticError from None
    try:
        with Session(engine) as session, session.begin():
            proposal_id = persist_proposal(
                session=session,
                access=access,
                bundle_id=bundle_id,
                run_id=run_id,
                extraction_id=extraction_id,
                provider=provider,
                result=result,
            )
    except (DataError, IntegrityError, ValidationError):
        # JSONB representation/constraint rejection must preserve the prior pending row.
        raise SemanticError from None
    enqueue_shadow(access=access, proposal_id=proposal_id)
