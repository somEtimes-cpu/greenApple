"""Authorized semantic publication and private candidate reads."""

import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, LedgerNotFound, require_minimum_role
from app.categories import SYSTEM_FALLBACK
from app.evidence_state import (
    EvidenceTransitionConflict,
    lock_bundle,
    transition_bundle,
)
from app.extraction_contracts import Confidence, DocumentExtraction, _ExtractionModel
from app.interpretation_context_service import build_interpretation_context
from app.models import (
    Category,
    DocumentExtractionRecord,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S
from app.proposal_validation import ProposalReferences, validate_proposal
from app.semantic import (
    SemanticError,
    SemanticResult,
    interpret,
    validate_semantic_result,
)
from app.semantic_contracts import (
    ContextPaymentMethod,
    SemanticModelProvider,
    SemanticProposal,
)


class ProposalNotFound(Exception):
    """Missing from the authorized ledger."""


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
        candidate = validate_proposal(
            checked.proposal,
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
        prompt_version=None,
        raw_model_output=checked.raw_output,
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
            )
        result = await interpret(provider, extraction=extraction, context=context)
    except ValidationError:
        raise SemanticError from None
    try:
        with Session(engine) as session, session.begin():
            persist_proposal(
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
