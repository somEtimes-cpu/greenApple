"""Receipt deletion: stored objects and readings go; a transaction saved from the
receipt is voided, never erased, and one the receipt was only attached to stays."""

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import PNG, UploadSetup, code
from test_evidence_viewer_http_postgres import process_upload, upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_actions_postgres import action_case, post

from app.auth.ledger import LedgerAccess
from app.evidence.cleanup import purge_pending
from app.jobs import evidence
from app.models import (
    AuditEvent,
    DocumentExtractionRecord,
    EvidenceBundle,
    EvidenceBundleStatus,
    EvidenceDeletion,
    EvidenceFile,
    LedgerMembership,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionItem,
    TransactionItemSource,
    TransactionProposal,
)
from app.proposals.semantic import create_semantic_provider

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]


def delete_receipt(
    setup: UploadSetup,
    bundle_id: UUID | str,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
) -> Any:
    actor = actor or setup.access
    return setup.client.delete(
        f"/api/v1/ledgers/{ledger or actor.ledger_id}/evidence/bundles/{bundle_id}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
    )


def bundle_keys(setup: UploadSetup, bundle_id: UUID) -> set[str]:
    with Session(setup.engine) as session:
        files = session.scalars(
            select(EvidenceFile).where(EvidenceFile.evidence_bundle_id == bundle_id)
        ).all()
        return {
            key
            for file in files
            for key in (
                file.original_storage_key,
                file.image_storage_key,
                file.preview_storage_key,
            )
            if key is not None
        }


def set_role(setup: UploadSetup, role: str) -> None:
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == setup.access.user_id,
            )
            .values(role=role)
        )


def count(setup: UploadSetup, model: Any, *where: Any) -> int:
    with Session(setup.engine) as session:
        return (
            session.scalar(select(func.count()).select_from(model).where(*where)) or 0
        )


def test_editor_deletes_receipt_objects_and_rows(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    receipt = setup.post([PNG, PNG + b"2"]).json()
    process_upload(setup, receipt)
    kept = setup.post([PNG + b"3"]).json()
    bundle = UUID(receipt["id"])
    keys = bundle_keys(setup, bundle)
    assert len(keys) > 2 and keys <= set(setup.storage._objects)
    others = set(setup.storage._objects) - keys
    set_role(setup, "editor")

    response = delete_receipt(setup, bundle)

    assert response.status_code == 204, response.text
    assert response.headers["cache-control"] == "no-store"
    assert set(setup.storage._objects) == others and others
    assert count(setup, EvidenceBundle, EvidenceBundle.id == bundle) == 0
    assert count(setup, EvidenceFile, EvidenceFile.evidence_bundle_id == bundle) == 0
    assert count(setup, EvidenceDeletion) == 0
    assert count(setup, EvidenceBundle, EvidenceBundle.id == UUID(kept["id"])) == 1
    with Session(setup.engine) as session:
        audit = session.scalars(
            select(AuditEvent).where(AuditEvent.event_type == "evidence.deleted")
        ).one()
        assert (audit.user_id, audit.resource_id, audit.metadata_json) == (
            setup.access.user_id,
            bundle,
            None,
        )
    code(delete_receipt(setup, bundle), 404, "not_found")


def test_other_users_and_viewers_cannot_delete(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    receipt = setup.post([PNG]).json()
    bundle = UUID(receipt["id"])
    objects = dict(setup.storage._objects)
    other = setup.other
    for actor, ledger, target in [
        (other, setup.access.ledger_id, bundle),
        (other, other.ledger_id, bundle),
        (setup.access, setup.access.ledger_id, uuid4()),
    ]:
        code(
            delete_receipt(setup, target, actor=actor, ledger=ledger), 404, "not_found"
        )
    set_role(setup, "viewer")
    code(delete_receipt(setup, bundle), 403, "insufficient_ledger_role")
    assert setup.storage._objects == objects
    assert count(setup, EvidenceBundle, EvidenceBundle.id == bundle) == 1
    assert count(setup, EvidenceDeletion) == 0


def test_receipt_being_prepared_is_not_deleted(upload_setup: UploadSetup) -> None:
    status = EvidenceBundleStatus.PREPROCESSING
    setup = upload_setup
    bundle = UUID(setup.post([PNG]).json()["id"])
    with setup.engine.begin() as conn:
        conn.execute(
            update(EvidenceBundle)
            .where(EvidenceBundle.id == bundle)
            .values(status=status.value)
        )
    objects = dict(setup.storage._objects)
    code(delete_receipt(setup, bundle), 409, "evidence_bundle_busy")
    assert setup.storage._objects == objects
    assert count(setup, EvidenceBundle, EvidenceBundle.id == bundle) == 1
    assert count(setup, EvidenceDeletion) == 0


@pytest.mark.parametrize("stage", ["extracting", "interpreting"])
def test_cancelling_mid_reading_removes_the_receipt_and_the_job_saves_nothing(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    case = extraction_setup
    setup = case.upload
    responses: list[int] = []

    def cancel() -> None:
        with Session(setup.engine) as session:
            status = session.scalar(
                select(EvidenceBundle.status).where(EvidenceBundle.id == case.bundle_id)
            )
        assert status == EvidenceBundleStatus(stage)
        responses.append(delete_receipt(setup, case.bundle_id).status_code)

    if stage == "extracting":
        extract = case.provider.extract

        async def extract_then_cancel(**kwargs: Any) -> Any:
            cancel()
            return await extract(**kwargs)

        monkeypatch.setattr(case.provider, "extract", extract_then_cancel)
    else:
        provider = create_semantic_provider()
        interpret = provider.interpret

        async def interpret_then_cancel(**kwargs: Any) -> Any:
            cancel()
            return await interpret(**kwargs)

        monkeypatch.setattr(provider, "interpret", interpret_then_cancel)
        monkeypatch.setattr(evidence, "create_semantic_provider", lambda: provider)
    assert case.run() is None
    assert responses == [204]
    assert count(setup, EvidenceBundle, EvidenceBundle.id == case.bundle_id) == 0
    assert count(setup, DocumentExtractionRecord) == 0
    assert count(setup, TransactionProposal) == 0
    assert setup.storage._objects == {}


def test_unsaved_reading_and_draft_go_with_the_receipt(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, _ = action_case
    setup = case.upload
    assert count(setup, TransactionProposal, TransactionProposal.id == proposal) == 1
    response = delete_receipt(setup, case.bundle_id)
    assert response.status_code == 204, response.text
    assert count(setup, TransactionProposal, TransactionProposal.id == proposal) == 0
    assert (
        count(
            setup,
            DocumentExtractionRecord,
            DocumentExtractionRecord.evidence_bundle_id == case.bundle_id,
        )
        == 0
    )
    assert setup.storage._objects == {}


def test_transaction_saved_from_the_receipt_is_voided_with_money_and_items_kept(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    setup = case.upload
    with Session(setup.engine) as session:
        stored = session.get(TransactionProposal, proposal)
        assert stored is not None
        stored.normalized_candidate = {
            **stored.normalized_candidate,
            "items": [
                {
                    "description": "Synthetic apples",
                    "total_amount": "0.0001",
                    "confidence": "0.9",
                },
                {"description": "Synthetic unknown line", "confidence": "0.4"},
            ],
        }
        session.commit()
    accepted = post(case, proposal, json=body)
    assert accepted.status_code == 201, accepted.text
    transaction = UUID(accepted.json()["id"])
    with Session(setup.engine) as session, session.begin():
        item = session.scalars(
            select(TransactionItem.id).where(
                TransactionItem.transaction_id == transaction
            )
        ).first()
        file = session.scalar(
            select(EvidenceFile.id).where(
                EvidenceFile.evidence_bundle_id == case.bundle_id
            )
        )
        assert item and file
        session.execute(
            insert(TransactionItemSource).values(
                transaction_item_id=item, evidence_file_id=file, raw_text="synthetic"
            )
        )
    assert count(setup, TransactionEvidence) == 1

    response = delete_receipt(setup, case.bundle_id)

    assert response.status_code == 204, response.text
    with Session(setup.engine) as session:
        saved = session.get(Transaction, transaction)
        assert saved is not None and saved.status == "voided"
        assert saved.amount == Decimal(body["amount"])
        voided = session.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type == "transaction.voided",
                AuditEvent.resource_id == transaction,
            )
        ).all()
        assert [event.user_id for event in voided] == [setup.access.user_id]
        allocations = session.scalars(
            select(TransactionAllocation.amount).where(
                TransactionAllocation.transaction_id == transaction
            )
        ).all()
        assert sum(allocations) == Decimal(body["amount"])
        descriptions = session.scalars(
            select(TransactionItem.raw_description)
            .where(TransactionItem.transaction_id == transaction)
            .order_by(TransactionItem.item_order)
        ).all()
        assert descriptions == ["Synthetic apples", "Synthetic unknown line"]
        kept = session.get(TransactionProposal, proposal)
        assert kept is not None and kept.status == "accepted"
        assert (kept.evidence_bundle_id, kept.document_extraction_id) == (None, None)
    assert count(setup, TransactionEvidence) == 0
    assert count(setup, TransactionItemSource) == 0
    assert setup.storage._objects == {}
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.access.user_id))
    }
    detail = setup.client.get(
        f"/api/v1/ledgers/{setup.access.ledger_id}/transactions/{transaction}",
        headers=headers,
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "voided"
    assert len(detail.json()["items"]) == 2


def test_transaction_the_receipt_was_only_attached_to_stays(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    setup = case.upload
    accepted = post(case, proposal, json=body)
    assert accepted.status_code == 201, accepted.text
    transaction = UUID(accepted.json()["id"])
    # As if the payment had been typed in and the receipt attached afterwards.
    with Session(setup.engine) as session, session.begin():
        session.execute(
            update(Transaction)
            .where(Transaction.id == transaction)
            .values(created_from_proposal_id=None)
        )
    assert count(setup, TransactionEvidence) == 1

    response = delete_receipt(setup, case.bundle_id)

    assert response.status_code == 204, response.text
    with Session(setup.engine) as session:
        saved = session.get(Transaction, transaction)
        assert saved is not None and saved.status == "confirmed"
        assert saved.amount == Decimal(body["amount"])
    assert count(setup, TransactionEvidence) == 0
    assert count(setup, AuditEvent, AuditEvent.event_type == "transaction.voided") == 0


def test_purge_leaves_objects_of_a_live_bundle(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    bundle = UUID(setup.post([PNG]).json()["id"])
    keys = bundle_keys(setup, bundle)
    with setup.engine.begin() as conn:
        conn.execute(
            insert(EvidenceDeletion),
            [
                {
                    "key": key,
                    "ledger_id": setup.access.ledger_id,
                    "evidence_bundle_id": bundle,
                }
                for key in keys
            ],
        )
    removed = asyncio.run(
        purge_pending(
            engine=setup.engine,
            storage=setup.storage,
            ledger_ids=[setup.access.ledger_id],
        )
    )
    assert removed == 0 and keys <= set(setup.storage._objects)
