"""Reviewed acceptance is atomic, tenant scoped, precise and proposal-idempotent."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_http_postgres import published

from app.auth.ledger import InsufficientLedgerRole, LedgerNotFound
from app.categories.defaults import seed_default_categories
from app.evidence.processing import request_evidence_processing
from app.models import (
    AuditEvent,
    Category,
    CorrectionEvent,
    EvidenceBundle,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S
from app.proposals import service as proposal_service
from app.proposals.service import accept_proposal
from app.transactions import service as transaction_service
from app.transactions.contracts import (
    TransactionCreate,
    TransactionDetail,
    TransactionEvidenceLink,
)

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


@pytest.fixture
def action_case(
    extraction_setup: ExtractionSetup,
) -> tuple[ExtractionSetup, UUID, dict[str, Any]]:
    case = extraction_setup
    proposal = published(case)
    with Session(case.upload.engine) as session, session.begin():
        seed_default_categories(
            session=session,
            user_id=case.upload.access.user_id,
            ledger_id=case.upload.access.ledger_id,
        )
        category = session.scalar(
            select(Category.id).where(
                Category.ledger_id == case.upload.access.ledger_id,
                Category.name == "Unclassified",
            )
        )
        assert category
    return (
        case,
        proposal,
        {
            "direction": "outflow",
            "transaction_kind": "purchase",
            "amount": "12.3456",
            "currency": "USD",
            "occurred_on": "2026-10-19",
            "merchant_display_name": "Reviewed merchant",
            "notes": "Reviewed notes",
            "allocations": [{"category_id": str(category), "amount": "12.3456"}],
        },
    )


def post(
    case: ExtractionSetup, proposal: UUID, action: str = "accept", **kwargs: Any
) -> Any:
    setup = case.upload
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", setup.access.ledger_id)
    return setup.client.post(
        f"/api/v1/ledgers/{ledger}/proposals/{proposal}/{action}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **kwargs,
    )


def assert_pending(
    case: ExtractionSetup, proposal: UUID, status: S = S.REVIEW_REQUIRED
) -> None:
    with Session(case.upload.engine) as session:
        row = session.get(TransactionProposal, proposal)
        assert row and row.status == "pending" and row.accepted_at is None
        bundle = session.get(EvidenceBundle, case.bundle_id)
        assert bundle and bundle.status == status
        for model in (
            Transaction,
            TransactionAllocation,
            TransactionEvidence,
            CorrectionEvent,
        ):
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.ledger_id == case.upload.access.ledger_id)
                )
                == 0
            )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.ledger_id == case.upload.access.ledger_id,
                    AuditEvent.resource_type == "transaction",
                )
            )
            == 0
        )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_accept_user_values_unclassified_evidence_audit_and_repeat(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
    role: str,
) -> None:
    case, proposal, body = action_case
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == case.upload.access.ledger_id)
            .values(role=role)
        )
    first = post(case, proposal, json=body)
    assert first.status_code == 201, first.text
    assert first.headers["Cache-Control"] == "no-store"
    detail = first.json()
    assert detail["amount"] == "12.3456" and detail["status"] == "confirmed"
    assert detail["merchant_display_name"] == body["merchant_display_name"]
    assert detail["allocations"] == body["allocations"]
    # Wire-valid retry values are ignored even with bad references and totals.
    retry = {**body, "amount": "99.0000", "payment_method_id": str(uuid4())}
    retry["allocations"] = [{"category_id": str(uuid4()), "amount": "0.0001"}]
    second = post(case, proposal, json=retry)
    assert second.status_code == 200 and second.json() == detail
    with Session(case.upload.engine) as session:
        tx = session.scalar(
            select(Transaction).where(Transaction.created_from_proposal_id == proposal)
        )
        assert tx and tx.id == UUID(detail["id"]) and tx.amount == Decimal("12.3456")
        assert tx.created_by_user_id == case.upload.access.user_id
        allocations = list(
            session.scalars(
                select(TransactionAllocation).where(
                    TransactionAllocation.transaction_id == tx.id
                )
            )
        )
        assert len(allocations) == 1 and allocations[0].amount == Decimal("12.3456")
        assert allocations[0].source == "user" and allocations[0].user_confirmed
        link = session.scalar(
            select(TransactionEvidence).where(
                TransactionEvidence.transaction_id == tx.id
            )
        )
        assert link and link.evidence_bundle_id == case.bundle_id
        p = session.get(TransactionProposal, proposal)
        bundle = session.get(EvidenceBundle, case.bundle_id)
        assert p and p.status == "accepted" and p.accepted_at and p.rejected_at is None
        assert bundle and bundle.status == S.SAVED
        assert list(
            session.scalars(
                select(AuditEvent.event_type)
                .where(AuditEvent.resource_id == tx.id)
                .order_by(AuditEvent.event_type)
            )
        ) == ["transaction.created", "transaction.evidence_attached"]
        assert (
            session.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(Transaction.created_from_proposal_id == proposal)
            )
            == 1
        )
    processing = request_evidence_processing(
        engine=case.upload.engine, access=case.upload.access, bundle_id=case.bundle_id
    )
    assert processing.status == S.SAVED
    assert case.run() is None
    assert post(case, proposal, json=body).json() == detail
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(Transaction.created_from_proposal_id == proposal)
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(TransactionProposal)
                .where(TransactionProposal.evidence_bundle_id == case.bundle_id)
            )
            == 1
        )


@pytest.mark.parametrize(
    "invalid",
    [
        "sum",
        "foreign_category",
        "foreign_payment",
        "inactive_category",
        "wrong_direction",
        "inactive_payment",
        "precision",
        "missing_body",
    ],
)
def test_invalid_input_rolls_back_all_writes(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], invalid: str
) -> None:
    case, proposal, body = action_case
    with Session(case.upload.engine) as session, session.begin():
        if invalid in {"foreign_category", "inactive_category", "wrong_direction"}:
            category = Category(
                ledger_id=case.upload.other.ledger_id
                if invalid == "foreign_category"
                else case.upload.access.ledger_id,
                name="Test category",
                direction_scope="inflow" if invalid == "wrong_direction" else "both",
                is_active=invalid != "inactive_category",
            )
            session.add(category)
            session.flush()
            body["allocations"][0]["category_id"] = str(category.id)
        if invalid in {"foreign_payment", "inactive_payment"}:
            payment = PaymentMethod(
                ledger_id=case.upload.other.ledger_id
                if invalid == "foreign_payment"
                else case.upload.access.ledger_id,
                type="cash",
                active=invalid != "inactive_payment",
            )
            session.add(payment)
            session.flush()
            body["payment_method_id"] = str(payment.id)
    if invalid == "sum":
        body["allocations"][0]["amount"] = "12.3455"
    if invalid == "precision":
        body["amount"] = "12.34567"
    response = (
        post(case, proposal, json=body)
        if invalid != "missing_body"
        else case.upload.client.post(
            f"/api/v1/ledgers/{case.upload.access.ledger_id}/proposals/{proposal}/accept",
            headers={
                "Authorization": "Bearer "
                + case.upload.token_for(subject=str(case.upload.access.user_id)),
                "Content-Type": "application/json",
            },
        )
    )
    assert response.status_code == 422, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert "Reviewed" not in response.text
    assert_pending(case, proposal)


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_roles_and_foreign_paths(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], action: str
) -> None:
    case, proposal, body = action_case
    args = {"json": body} if action == "accept" else {}
    for actor, ledger, target in [
        (case.upload.other, case.upload.access.ledger_id, proposal),
        (case.upload.other, case.upload.other.ledger_id, proposal),
        (case.upload.access, case.upload.access.ledger_id, uuid4()),
    ]:
        response = post(case, target, action, actor=actor, ledger=ledger, **args)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    with case.upload.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=case.upload.access.ledger_id,
                user_id=case.upload.other.user_id,
                role="viewer",
            )
        )
    assert (
        post(case, proposal, action, actor=case.upload.other, **args).status_code == 403
    )
    assert_pending(case, proposal)


@pytest.mark.parametrize("state", ["rejected", "superseded"])
def test_accept_conflicts(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], state: str
) -> None:
    case, proposal, body = action_case
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == proposal)
            .values(
                status=state,
                rejected_at=datetime.now(UTC) if state == "rejected" else None,
            )
        )
    response = post(case, proposal, json=body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "proposal_state_conflict"
    if state == "superseded":
        assert post(case, proposal, "reject").status_code == 409


@pytest.mark.parametrize("failure", ["audit", "link", "transition", "projection"])
def test_late_failure_rolls_back(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    case, proposal, body = action_case

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("PRIVATE FAILURE")

    if failure == "audit":
        monkeypatch.setattr(transaction_service, "_insert_transaction_audit", fail)
    elif failure == "link":
        original = transaction_service.change_transaction_evidence_in_transaction

        def link_then_fail(**kwargs: Any) -> TransactionEvidenceLink:
            original(**kwargs)
            raise RuntimeError("PRIVATE FAILURE")

        monkeypatch.setattr(
            proposal_service,
            "change_transaction_evidence_in_transaction",
            link_then_fail,
        )
    elif failure == "transition":
        from app.evidence.state import transition_bundle

        original_transition = transition_bundle

        def transition_then_fail(**kwargs: Any) -> None:
            original_transition(**kwargs)
            fail()

        monkeypatch.setattr(proposal_service, "transition_bundle", transition_then_fail)
    else:
        monkeypatch.setattr(transaction_service, "_detail", fail)
    response = post(case, proposal, json=body)
    assert response.status_code == 500 and "PRIVATE" not in response.text
    assert_pending(case, proposal)


def test_concurrent_accept_serializes_two_sessions(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    gate = Barrier(2)

    def accept() -> tuple[TransactionDetail, bool]:
        with Session(case.upload.engine) as session:
            gate.wait(timeout=5)
            return accept_proposal(
                session=session,
                access=case.upload.access,
                proposal_id=proposal,
                data=TransactionCreate.model_validate(body),
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: accept(), range(2)))
    assert sorted(created for _, created in results) == [False, True]
    assert results[0][0] == results[1][0]
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(Transaction.created_from_proposal_id == proposal)
            )
            == 1
        )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_reject_is_idempotent_and_accepted_conflicts(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
    role: str,
) -> None:
    case, proposal, body = action_case
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == case.upload.access.ledger_id)
            .values(role=role)
        )
    first = post(case, proposal, "reject")
    assert first.status_code == 200 and first.json()["status"] == "rejected"
    with Session(case.upload.engine) as session:
        rejected_at = session.scalar(
            select(TransactionProposal.rejected_at).where(
                TransactionProposal.id == proposal
            )
        )
        assert rejected_at
    assert post(case, proposal, "reject").json() == first.json()
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(TransactionProposal.rejected_at).where(
                    TransactionProposal.id == proposal
                )
            )
            == rejected_at
        )
        assert (
            session.scalar(
                select(EvidenceBundle.status).where(EvidenceBundle.id == case.bundle_id)
            )
            == S.REVIEW_REQUIRED
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(Transaction.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
    assert post(case, proposal, json=body).status_code == 409
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == proposal)
            .values(status="pending", rejected_at=None)
        )
    assert post(case, proposal, json=body).status_code == 201
    assert post(case, proposal, "reject").status_code == 409


@pytest.mark.parametrize("revocation", ["demoted", "removed"])
def test_stale_service_authority_is_rechecked(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], revocation: str
) -> None:
    case, proposal, body = action_case
    with case.upload.engine.begin() as conn:
        condition = LedgerMembership.ledger_id == case.upload.access.ledger_id
        conn.execute(
            delete(LedgerMembership).where(condition)
            if revocation == "removed"
            else update(LedgerMembership).where(condition).values(role="viewer")
        )
    with (
        Session(case.upload.engine) as session,
        pytest.raises(
            LedgerNotFound if revocation == "removed" else InsufficientLedgerRole
        ),
    ):
        accept_proposal(
            session=session,
            access=case.upload.access,
            proposal_id=proposal,
            data=TransactionCreate.model_validate(body),
        )
    assert_pending(case, proposal)


def test_reprocessing_conflict_preserves_pending(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    request_evidence_processing(
        engine=case.upload.engine, access=case.upload.access, bundle_id=case.bundle_id
    )
    assert post(case, proposal, json=body).status_code == 409
    assert_pending(case, proposal, S.QUEUED)


def test_zero_amount_without_bundle_uses_reviewed_values_only(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == proposal)
            .values(
                origin="manual_assist",
                evidence_bundle_id=None,
                document_extraction_id=None,
                raw_model_output={"private": "MODEL MUST NOT BE SAVED"},
            )
        )
    body.update(amount="0.0000", allocations=[])
    response = post(case, proposal, json=body)
    assert response.status_code == 201, response.text
    assert response.json()["amount"] == "0.0000"
    assert response.json()["allocations"] == []
    assert "MODEL MUST" not in response.text
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(TransactionEvidence)
                .where(TransactionEvidence.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
        assert (
            session.scalar(
                select(EvidenceBundle.status).where(EvidenceBundle.id == case.bundle_id)
            )
            == S.REVIEW_REQUIRED
        )


def test_accept_openapi_keeps_manual_contract_and_adds_optional_items(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, _, _ = action_case
    paths = case.upload.app.openapi()["paths"]
    manual = paths["/api/v1/ledgers/{ledger_id}/transactions"]["post"]
    accept = paths["/api/v1/ledgers/{ledger_id}/proposals/{proposal_id}/accept"]["post"]
    manual_schema = manual["requestBody"]["content"]["application/json"]["schema"]
    accept_schema = accept["requestBody"]["content"]["application/json"]["schema"]
    assert accept_schema["required"] == manual_schema["required"]
    assert accept_schema["additionalProperties"] is False
    assert {
        key: value
        for key, value in accept_schema["properties"].items()
        if key != "items"
    } == manual_schema["properties"]
    assert accept_schema["properties"]["items"]["maxItems"] == 500
    assert set(accept_schema["properties"]["items"]["items"]["required"]) == {
        "item_order",
        "category_id",
    }
    assert accept["requestBody"]["required"] is True
    assert (
        accept["responses"]["201"]["content"] == manual["responses"]["201"]["content"]
    )
    assert (
        accept["responses"]["200"]["content"] == accept["responses"]["201"]["content"]
    )
