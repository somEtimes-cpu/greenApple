"""Delete one receipt: its stored objects and what was read from it.

A transaction saved from this receipt goes with it: it is voided, never erased,
so it leaves totals and the default History but stays on record. A transaction
the receipt was only attached to stays and just loses the link and the item
sources quoted from it. Unsaved proposals made from the receipt are deleted.
"""

from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.base import Base
from app.evidence.cleanup import queue_evidence_objects
from app.evidence.contracts import EvidenceBundleBusy, EvidenceDeletionUnavailable
from app.evidence.state import lock_bundle
from app.models import (
    AuditEvent,
    DecisionShadowResult,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceFile,
    Transaction,
    TransactionEvidence,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S
from app.transactions.service import void_locked_transaction

# Preparing writes image objects that deleting now would orphan. Reading and
# interpreting write only rows fenced by the processing run, so a job whose
# receipt is cancelled mid-way finds it gone and saves nothing.
_BUSY = frozenset({S.PREPROCESSING})


def delete_evidence_bundle_for_ledger(
    *, session: Session, access: LedgerAccess, bundle_id: UUID
) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with session.begin():
        bundle = lock_bundle(session, access, bundle_id)
        if bundle.status in _BUSY:
            raise EvidenceBundleBusy
        queue_evidence_objects(
            session,
            access,
            unavailable=EvidenceDeletionUnavailable,
            bundle_id=bundle_id,
        )
        of_bundle = (
            TransactionProposal.ledger_id == access.ledger_id,
            TransactionProposal.evidence_bundle_id == bundle_id,
        )
        files = select(EvidenceFile.id).where(
            EvidenceFile.ledger_id == access.ledger_id,
            EvidenceFile.evidence_bundle_id == bundle_id,
        )
        sources = Base.metadata.tables["transaction_item_sources"]
        session.execute(delete(sources).where(sources.c.evidence_file_id.in_(files)))
        session.execute(
            delete(TransactionEvidence).where(
                TransactionEvidence.ledger_id == access.ledger_id,
                TransactionEvidence.evidence_bundle_id == bundle_id,
            )
        )
        accepted = select(TransactionProposal.id).where(
            *of_bundle, TransactionProposal.status == "accepted"
        )
        made_here = session.scalars(
            select(Transaction.id)
            .where(
                Transaction.ledger_id == access.ledger_id,
                Transaction.created_from_proposal_id.in_(accepted),
                Transaction.status == "confirmed",
            )
            .order_by(Transaction.id)
        ).all()
        for transaction_id in made_here:
            void_locked_transaction(
                connection=session.connection(),
                access=access,
                transaction_id=transaction_id,
            )
        # Accepted proposals record how a saved transaction was made; keep them.
        session.execute(
            update(TransactionProposal)
            .where(*of_bundle, TransactionProposal.status == "accepted")
            .values(evidence_bundle_id=None, document_extraction_id=None)
        )
        drafts = select(TransactionProposal.id).where(*of_bundle)
        session.execute(
            delete(DecisionShadowResult).where(
                DecisionShadowResult.ledger_id == access.ledger_id,
                DecisionShadowResult.proposal_id.in_(drafts),
            )
        )
        session.execute(delete(TransactionProposal).where(*of_bundle))
        session.execute(
            delete(DocumentExtractionRecord).where(
                DocumentExtractionRecord.ledger_id == access.ledger_id,
                DocumentExtractionRecord.evidence_bundle_id == bundle_id,
            )
        )
        session.execute(
            delete(EvidenceFile).where(
                EvidenceFile.ledger_id == access.ledger_id,
                EvidenceFile.evidence_bundle_id == bundle_id,
            )
        )
        session.execute(
            delete(EvidenceBundle).where(
                EvidenceBundle.ledger_id == access.ledger_id,
                EvidenceBundle.id == bundle_id,
            )
        )
        session.add(
            AuditEvent(
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                event_type="evidence.deleted",
                resource_type="evidence_bundle",
                resource_id=bundle_id,
                metadata_json=None,
            )
        )
