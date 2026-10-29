"""Decimal metrics on accepted allocations; every side of the join is ledger-scoped."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from test_decision_client import MODEL
from test_decision_shadow_postgres import seed, shadow_cleanup, stored_proposal
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_semantic import proposal

from app.auth.ledger import LedgerAccess
from app.decision_shadow.report import decision_report
from app.models import (
    AllocationSource,
    Category,
    DecisionShadowResult,
    Transaction,
    TransactionAllocation,
    TransactionDirection,
    TransactionKind,
    TransactionProposal,
    TransactionStatus,
)

__all__ = ["upload_setup", "shadow_cleanup"]


def fixture_result(
    setup: UploadSetup,
    *,
    access: LedgerAccess,
    confidence: str = "0.95",
    choice: UUID | None = None,
    truth: UUID | None = None,
    baseline: UUID | None = None,
    status: str = "ok",
    mock: bool = False,
) -> UUID:
    target = stored_proposal(setup, access)
    candidate = proposal()
    candidate.allocations[0] = candidate.allocations[0].model_copy(
        update={"category_id": baseline}
    )
    with Session(setup.engine) as session, session.begin():
        session.execute(
            update(TransactionProposal)
            .where(
                TransactionProposal.ledger_id == access.ledger_id,
                TransactionProposal.id == target,
            )
            .values(
                normalized_candidate=candidate.model_dump(mode="json"),
                semantic_provider="mock" if mock else "gemini",
            )
        )
        session.add(
            DecisionShadowResult(
                ledger_id=access.ledger_id,
                proposal_id=target,
                model=MODEL,
                status=status,
                choice_category_id=choice,
                probability=Decimal(".99") if status == "ok" else None,
                confidence=Decimal(confidence) if status == "ok" else None,
                options_count=2,
                truncated=False,
                input_tokens=112 if status == "ok" else None,
                cost=Decimal(".000004704") if status == "ok" else None,
                latency_ms=10,
            )
        )
        if truth is not None:
            session.execute(
                update(TransactionProposal)
                .where(TransactionProposal.id == target)
                .values(status="accepted", accepted_at=datetime.now(UTC))
            )
            transaction = Transaction(
                ledger_id=access.ledger_id,
                created_from_proposal_id=target,
                direction=TransactionDirection.OUTFLOW,
                transaction_kind=TransactionKind.PURCHASE,
                amount=Decimal("2.0001"),
                currency="USD",
                occurred_on=date(2026, 10, 22),
                created_by_user_id=access.user_id,
            )
            session.add(transaction)
            session.flush()
            session.add(
                TransactionAllocation(
                    ledger_id=access.ledger_id,
                    transaction_id=transaction.id,
                    category_id=truth,
                    amount=Decimal("2.0001"),
                    source=AllocationSource.USER,
                )
            )
    return target


def category_ids(setup: UploadSetup, access: LedgerAccess) -> dict[str, UUID]:
    with Session(setup.engine) as session:
        return dict(
            session.execute(
                select(Category.name, Category.id).where(
                    Category.ledger_id == access.ledger_id
                )
            )
            .tuples()
            .all()
        )


def test_decimal_buckets_baseline_unclassified_and_ledger_scope(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    seed(setup)
    ids = category_ids(setup, setup.access)
    food, unknown = ids["Food"], ids["Unclassified"]
    for confidence, truth, choice, baseline in (
        ("0", food, food, food),
        (".5", food, unknown, food),
        (".8", unknown, unknown, food),
        (".95", food, unknown, unknown),
        ("1", unknown, unknown, None),
    ):
        fixture_result(
            setup,
            access=setup.access,
            confidence=confidence,
            truth=truth,
            choice=choice,
            baseline=baseline,
        )
    fixture_result(setup, access=setup.access, status="skipped")
    fixture_result(setup, access=setup.access, status="failed")
    other = category_ids(setup, setup.other)["Food"]
    fixture_result(setup, access=setup.other, truth=other, choice=other, baseline=other)
    first = decision_report(engine=setup.engine, ledger_id=setup.access.ledger_id)
    assert [(b.count, b.correct) for b in first.buckets] == [
        (1, 1),
        (1, 0),
        (1, 1),
        (2, 1),
    ]
    assert first.argon.count == first.agreement.count == 5
    assert (
        first.argon.ratio()
        == first.paired_decision.ratio()
        == first.agreement.ratio()
        == "0.6000"
    )
    assert first.cost == Decimal(".000023520")
    assert first.unknown_cost == 1
    assert first.statuses == {"ok": 5, "skipped": 1, "failed": 1}
    assert "Total known cost=0.000023520000000000 unknown_cost=1" in first.render()
    second = decision_report(engine=setup.engine, ledger_id=setup.other.ledger_id)
    assert second.argon.count == 1 and second.argon.ratio() == "1.0000"
    assert second.cost == Decimal(".000004704") and second.statuses == {
        "ok": 1,
        "skipped": 0,
        "failed": 0,
    }


def test_largest_allocation_and_uuid_ties(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    seed(setup)
    ids = category_ids(setup, setup.access)
    first, second = sorted((ids["Food"], ids["Unclassified"]))
    target = fixture_result(
        setup, access=setup.access, truth=first, choice=second, baseline=second
    )
    with Session(setup.engine) as session, session.begin():
        tx_id = session.scalar(
            select(Transaction.id).where(Transaction.created_from_proposal_id == target)
        )
        assert tx_id
        session.add(
            TransactionAllocation(
                ledger_id=setup.access.ledger_id,
                transaction_id=tx_id,
                category_id=second,
                amount=Decimal("2.0002"),
                source=AllocationSource.USER,
            )
        )
        session.execute(
            update(Transaction)
            .where(Transaction.id == tx_id)
            .values(amount=Decimal("4.0003"))
        )
    assert (
        decision_report(engine=setup.engine, ledger_id=setup.access.ledger_id)
        .buckets[3]
        .correct
        == 1
    )
    with setup.engine.begin() as connection:
        connection.execute(
            update(TransactionAllocation)
            .where(TransactionAllocation.transaction_id == tx_id)
            .values(amount=Decimal("2.0001"))
        )
        connection.execute(
            update(Transaction)
            .where(Transaction.id == tx_id)
            .values(amount=Decimal("4.0002"))
        )
    assert (
        decision_report(engine=setup.engine, ledger_id=setup.access.ledger_id)
        .buckets[3]
        .correct
        == 0
    )


def test_unaccepted_void_zero_and_mock_are_not_argon_accuracy(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    seed(setup)
    food = category_ids(setup, setup.access)["Food"]
    fixture_result(setup, access=setup.access, choice=food)
    fixture_result(
        setup, access=setup.access, choice=food, truth=food, baseline=food, mock=True
    )
    target = fixture_result(
        setup, access=setup.access, choice=food, truth=food, baseline=food
    )
    with setup.engine.begin() as connection:
        connection.execute(
            update(Transaction)
            .where(Transaction.created_from_proposal_id == target)
            .values(status=TransactionStatus.VOIDED)
        )
    zero = fixture_result(
        setup, access=setup.access, choice=food, truth=food, baseline=food
    )
    rejected = fixture_result(setup, access=setup.access, choice=food)
    with setup.engine.begin() as connection:
        tx_id = connection.scalar(
            select(Transaction.id).where(Transaction.created_from_proposal_id == zero)
        )
        connection.execute(
            delete(TransactionAllocation).where(
                TransactionAllocation.transaction_id == tx_id
            )
        )
        connection.execute(
            update(Transaction).where(Transaction.id == tx_id).values(amount=Decimal(0))
        )
        connection.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == rejected)
            .values(status="rejected", rejected_at=datetime.now(UTC))
        )
    report = decision_report(engine=setup.engine, ledger_id=setup.access.ledger_id)
    assert report.unlabeled == 4 and report.excluded_baseline == 1
    assert report.argon.count == 0 and report.argon.ratio() == "n/a"
    assert report.buckets[3].count == report.buckets[3].correct == 1
