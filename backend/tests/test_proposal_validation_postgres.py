"""Hostile providers cannot persist foreign references or lose unallocated money."""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, tzinfo
from decimal import Decimal
from typing import Any, Self
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, insert, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import (
    ExtractionSetup,
    assert_state,
    extraction_setup,
)
from test_proposal_pipeline_postgres import next_run, rows
from test_proposal_validation import allocation, candidate
from test_semantic import PRIVATE_TEXT, ResultProvider

from app.auth.ledger import LedgerNotFound
from app.category_preferences import application as preference_application
from app.jobs import evidence
from app.models import Category, Ledger, PaymentMethod
from app.models import EvidenceBundleStatus as S
from app.proposals import service as proposal_service
from app.proposals.semantic_contracts import ProposedItem, SemanticProposal
from app.proposals.service import load_proposal_references
from app.proposals.validation import validate_proposal

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


@pytest.fixture
def refs_setup(
    extraction_setup: ExtractionSetup,
) -> Iterator[tuple[ExtractionSetup, dict[str, UUID]]]:
    case = extraction_setup
    ids = {
        key: uuid4()
        for key in (
            "active",
            "income",
            "inactive",
            "foreign",
            "fallback",
            "payment",
            "inactive_payment",
            "foreign_payment",
        )
    }
    a, b = case.upload.access.ledger_id, case.upload.other.ledger_id
    with case.upload.engine.begin() as connection:
        for name in ("active", "income", "inactive", "foreign", "fallback"):
            connection.execute(
                insert(Category).values(
                    id=ids[name],
                    ledger_id=b if name == "foreign" else a,
                    name="Unclassified" if name == "fallback" else name,
                    direction_scope="inflow" if name == "income" else "both",
                    is_active=name != "inactive",
                    is_system=name == "fallback",
                )
            )
        for name in ("payment", "inactive_payment", "foreign_payment"):
            connection.execute(
                insert(PaymentMethod).values(
                    id=ids[name],
                    ledger_id=b if name == "foreign_payment" else a,
                    type="card",
                    last_four="1234",
                    nickname=name,
                    active=name != "inactive_payment",
                )
            )
    try:
        yield case, ids
    finally:
        with case.upload.engine.begin() as connection:
            for model in (Category, PaymentMethod):
                connection.execute(delete(model).where(model.ledger_id.in_([a, b])))


@pytest.mark.parametrize(
    ("hint", "unknown"),
    [
        (" PAYMENT ", False),
        ("missing", True),
        ("inactive_payment", True),
        ("foreign_payment", True),
    ],
)
def test_active_references_are_ledger_scoped(
    refs_setup: tuple[ExtractionSetup, dict[str, UUID]], hint: str, unknown: bool
) -> None:
    case, ids = refs_setup
    with Session(case.upload.engine) as session:
        refs, timezone = load_proposal_references(
            session=session, access=case.upload.access
        )
        assert refs.category_scopes == {
            ids["active"]: "both",
            ids["income"]: "inflow",
            ids["fallback"]: "both",
        }
        assert refs.unclassified_id == ids["fallback"] and timezone == "UTC"
        assert [method.id for method in refs.payment_methods] == [ids["payment"]]
        with pytest.raises(LedgerNotFound):
            load_proposal_references(
                session=session,
                access=case.upload.access.model_copy(
                    update={"ledger_id": case.upload.other.ledger_id}
                ),
            )
    value = candidate(
        allocations=[allocation(ids["foreign"], "4"), allocation(ids["inactive"], "6")],
        payment_method_hint=hint,
    )
    result = validate_proposal(
        value, extraction=None, refs=refs, today=date(2026, 10, 19)
    )
    assert [(r.category_id, r.amount) for r in result.allocations] == [
        (None, Decimal(10))
    ]
    assert "unknown_category" in result.review_reasons
    assert ("unknown_payment_method" in result.review_reasons) == unknown


def test_reference_metadata_is_not_truncated(
    refs_setup: tuple[ExtractionSetup, dict[str, UUID]],
) -> None:
    case, _ = refs_setup
    categories = [uuid4() for _ in range(501)]
    methods = [uuid4() for _ in range(101)]
    with case.upload.engine.begin() as connection:
        connection.execute(
            insert(Category),
            [
                {
                    "id": key,
                    "ledger_id": case.upload.access.ledger_id,
                    "name": f"Category {i}",
                    "direction_scope": "both",
                }
                for i, key in enumerate(categories)
            ],
        )
        connection.execute(
            insert(PaymentMethod),
            [
                {
                    "id": key,
                    "ledger_id": case.upload.access.ledger_id,
                    "type": "card",
                    "last_four": "1234",
                    "nickname": f"Method {i}",
                }
                for i, key in enumerate(methods)
            ],
        )
    with Session(case.upload.engine) as session:
        refs, _ = load_proposal_references(session=session, access=case.upload.access)
    assert set(categories) <= refs.category_scopes.keys()
    assert set(methods) <= {method.id for method in refs.payment_methods}


def test_hostile_provider_normalized_before_worker_publication(
    refs_setup: tuple[ExtractionSetup, dict[str, UUID]], monkeypatch: pytest.MonkeyPatch
) -> None:
    case, ids = refs_setup
    value = candidate(
        "54.7525",
        [
            allocation(ids["foreign"], "10"),
            allocation(ids["inactive"], "10"),
            allocation(ids["income"], "10"),
            allocation(ids["active"], "10"),
        ],
        payment_method_hint="foreign_payment",
    ).model_copy(
        update={
            "needs_review": False,
            "candidate_reimbursement_group_ids": [uuid4()],
            "items": [
                ProposedItem(
                    description="Synthetic",
                    category_id=ids["foreign"],
                    confidence=Decimal(1),
                ),
                ProposedItem(
                    description="Synthetic income category",
                    category_id=ids["income"],
                    confidence=Decimal(1),
                ),
                ProposedItem(
                    description="Synthetic fallback category",
                    category_id=ids["fallback"],
                    confidence=Decimal(1),
                ),
            ],
        }
    )
    monkeypatch.setattr(
        evidence, "create_semantic_provider", lambda: ResultProvider(value)
    )
    assert case.run() is None
    (stored,) = rows(case)
    result = SemanticProposal.model_validate_json(
        json.dumps(stored.normalized_candidate)
    )
    assert result.needs_review and not result.candidate_reimbursement_group_ids
    assert all(item.category_id is None for item in result.items)
    assert [(r.category_id, r.amount) for r in result.allocations] == [
        (ids["active"], Decimal(10)),
        (None, Decimal("44.7525")),
    ]
    assert sum(r.amount for r in result.allocations) == result.transaction.amount
    assert {
        "unknown_category",
        "category_direction_mismatch",
        "unknown_payment_method",
        "unsupported_reimbursement",
        "unallocated_remainder",
    } <= set(result.review_reasons)
    assert isinstance(stored.raw_model_output, dict)
    assert stored.raw_model_output["response"] == value.model_dump(mode="json")
    assert_state(case, S.REVIEW_REQUIRED)


@pytest.mark.parametrize(
    ("timezone", "future"), [("America/Chicago", True), ("Asia/Tokyo", False)]
)
def test_future_date_uses_ledger_day_at_publication(
    refs_setup: tuple[ExtractionSetup, dict[str, UUID]],
    monkeypatch: pytest.MonkeyPatch,
    timezone: str,
    future: bool,
) -> None:
    case, ids = refs_setup
    with case.upload.engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == case.upload.access.ledger_id)
            .values(timezone=timezone)
        )

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 10, 19, 2, tzinfo=UTC)

    monkeypatch.setattr(proposal_service, "datetime", Clock)
    value = candidate(
        "54.7525",
        [allocation(ids["active"], "54.7525")],
        occurred_on=date(2026, 10, 19),
    )
    monkeypatch.setattr(
        evidence, "create_semantic_provider", lambda: ResultProvider(value)
    )
    case.run()
    (stored,) = rows(case)
    assert ("future_date" in stored.normalized_candidate["review_reasons"]) == future


@pytest.mark.parametrize("previous", [False, True])
def test_validation_exception_is_private_and_atomic(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    previous: bool,
) -> None:
    case = extraction_setup
    if previous:
        case.run()
        case = next_run(case)
    before = [(row.id, row.status) for row in rows(case)]

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise ValueError(PRIVATE_TEXT)

    monkeypatch.setattr(preference_application, "validate_proposal", fail)
    with pytest.raises(evidence.EvidenceJobFailed, match="semantic_failed"):
        case.run()
    assert_state(case, S.FAILED, "semantic_failed")
    assert [(row.id, row.status) for row in rows(case)] == before
    assert case.stored() is not None and PRIVATE_TEXT not in caplog.text
