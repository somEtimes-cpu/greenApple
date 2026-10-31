"""Offline HTTP/JWT write-path, tenant, provenance and rollback proofs."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from random import Random
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, event, func, insert, select, update
from sqlalchemy.orm import Session
from test_corrections_postgres import baseline, patch
from test_evidence_jobs_postgres import job_runtime
from test_evidence_schema_postgres import bundle, file
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_actions_postgres import action_case, assert_pending, post

from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import (
    Category,
    CorrectionEvent,
    LedgerMembership,
    Merchant,
    Transaction,
    TransactionItem,
    TransactionItemSource,
    TransactionProposal,
)
from scripts.backfill_merchants import backfill_merchants

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]


def merchant_id(case: ExtractionSetup, transaction_id: UUID) -> UUID | None:
    with case.upload.engine.connect() as conn:
        return conn.scalar(
            select(Transaction.merchant_id).where(
                Transaction.ledger_id == case.upload.access.ledger_id,
                Transaction.id == transaction_id,
            )
        )


def seed_items(case: ExtractionSetup, proposal: UUID, body: dict[str, Any]) -> UUID:
    baseline(case, proposal, body)
    with Session(case.upload.engine) as session, session.begin():
        inactive = Category(
            ledger_id=case.upload.access.ledger_id,
            name="Inactive",
            direction_scope="both",
            is_active=False,
        )
        foreign = Category(
            ledger_id=case.upload.other.ledger_id,
            name="Foreign",
            direction_scope="both",
        )
        session.add_all([inactive, foreign])
        session.flush()
        own_file = file(
            session,
            ledger_id=case.upload.access.ledger_id,
            bundle_id=case.bundle_id,
            order=19,
        )
        foreign_bundle = bundle(
            session,
            user_id=case.upload.other.user_id,
            ledger_id=case.upload.other.ledger_id,
        )
        foreign_file = file(
            session,
            ledger_id=case.upload.other.ledger_id,
            bundle_id=foreign_bundle,
            order=0,
        )
        other_bundle = bundle(
            session,
            user_id=case.upload.access.user_id,
            ledger_id=case.upload.access.ledger_id,
        )
        wrong_bundle_file = file(
            session,
            ledger_id=case.upload.access.ledger_id,
            bundle_id=other_bundle,
            order=0,
        )
        candidate = session.scalar(
            select(TransactionProposal.normalized_candidate).where(
                TransactionProposal.id == proposal
            )
        )
        assert candidate is not None
        candidate = {
            **candidate,
            "items": [
                {
                    "description": "Synthetic fractional item",
                    "quantity": "0.3333",
                    "unit_price": "0.3333",
                    "total_amount": "999.9999",
                    "confidence": "0.9876",
                    "category_id": body["allocations"][0]["category_id"],
                    "sources": [
                        {
                            "evidence_file_id": key,
                            "line_index": 7,
                            "bounding_box": ["0.1", "0.2", "0.3", "0.4"],
                            "raw_text": "synthetic raw",
                            "confidence": "0.8765",
                        }
                        for key in (
                            str(own_file).upper(),
                            str(foreign_file),
                            str(wrong_bundle_file),
                            "x" * 36,
                        )
                    ],
                },
                {
                    "description": "Inactive category",
                    "category_id": str(inactive.id),
                    "confidence": "1",
                },
                {
                    "description": "Foreign category",
                    "category_id": str(foreign.id),
                    "confidence": "1",
                },
                {
                    "description": "Unknown category",
                    "category_id": str(uuid4()),
                    "confidence": "1",
                },
                {"description": "No source or category", "confidence": "0"},
            ],
        }
        session.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == proposal)
            .values(normalized_candidate=candidate)
        )
    return own_file


@pytest.mark.parametrize("member", [False, True])
def test_accept_items_replay_and_member_update(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], member: bool
) -> None:
    case, proposal, body = action_case
    own_file = seed_items(case, proposal, body)
    actor = case.upload.other if member else case.upload.access
    if member:
        with case.upload.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=case.upload.access.ledger_id,
                    user_id=actor.user_id,
                    role="editor",
                )
            )
    response = post(case, proposal, actor=actor, json=body)
    assert response.status_code == 201, response.text
    detail = response.json()
    assert "merchant_id" not in detail and len(detail["items"]) == 5
    key = UUID(detail["id"])
    original_merchant = merchant_id(case, key)
    assert original_merchant is not None
    with Session(case.upload.engine) as session:
        items = list(
            session.scalars(
                select(TransactionItem)
                .where(
                    TransactionItem.ledger_id == case.upload.access.ledger_id,
                    TransactionItem.transaction_id == key,
                )
                .order_by(TransactionItem.item_order)
            )
        )
        assert [item.item_order for item in items] == list(range(5))
        assert items[0].quantity == items[0].unit_price == Decimal("0.3333")
        assert items[0].total_amount == Decimal("999.9999")
        assert items[0].confidence == Decimal("0.9876")
        assert items[0].category_id == UUID(body["allocations"][0]["category_id"])
        assert all(item.category_id is None for item in items[1:])
        assert all(not item.user_confirmed for item in items)
        sources = list(
            session.scalars(
                select(TransactionItemSource)
                .join(TransactionItem)
                .where(
                    TransactionItem.ledger_id == case.upload.access.ledger_id,
                    TransactionItem.transaction_id == key,
                )
            )
        )
        assert len(sources) == 1
        source = sources[0]
        assert source.evidence_file_id == own_file and source.page_index is None
        assert source.bounding_box == ["0.1", "0.2", "0.3", "0.4"]
        assert (
            source.raw_text == "synthetic raw"
            and source.extraction_confidence == Decimal("0.8765")
        )
        item_ids = {item.id for item in items}
    assert (
        post(
            case,
            proposal,
            actor=actor,
            json={**body, "merchant_display_name": "Retry must not write"},
        ).json()
        == detail
    )
    assert (
        patch(case, key, {"notes": "unrelated change"}, other=member).status_code == 200
    )
    assert merchant_id(case, key) == original_merchant
    assert (
        patch(case, key, {"merchant_display_name": "Renamed"}, other=member).status_code
        == 200
    )
    assert merchant_id(case, key) not in (None, original_merchant)
    assert (
        patch(case, key, {"merchant_display_name": None}, other=member).status_code
        == 200
    )
    assert merchant_id(case, key) is None
    with Session(case.upload.engine) as session:
        assert (
            set(
                session.scalars(
                    select(TransactionItem.id).where(
                        TransactionItem.transaction_id == key
                    )
                )
            )
            == item_ids
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(Merchant)
                .where(Merchant.ledger_id == case.upload.access.ledger_id)
            )
            == 2
        )
        assert (
            "merchant_id"
            not in session.scalars(
                select(CorrectionEvent.field_name).where(
                    CorrectionEvent.entity_id == key
                )
            ).all()
        )


def test_manual_create_and_text_accept_without_items(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body, text=True)
    accepted = post(case, proposal, json=body)
    assert accepted.status_code == 201
    manual = case.upload.client.post(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/transactions",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(case.upload.access.user_id))
        },
        json={**body, "merchant_display_name": "ＲＥＶＩＥＷＥＤ  merchant"},
    )
    assert manual.status_code == 201
    assert manual.json()["merchant_display_name"] == "ＲＥＶＩＥＷＥＤ  merchant"
    assert merchant_id(case, UUID(manual.json()["id"])) == merchant_id(
        case, UUID(accepted.json()["id"])
    )
    with case.upload.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(TransactionItem)
                .where(TransactionItem.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
        assert (
            conn.scalar(
                select(Merchant.canonical_name).where(
                    Merchant.ledger_id == case.upload.access.ledger_id
                )
            )
            == body["merchant_display_name"]
        )


def test_foreign_accept_update_and_reads_are_denied(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        assert (
            post(
                case, proposal, actor=case.upload.other, ledger=ledger, json=body
            ).status_code
            == 404
        )
    with case.upload.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(Merchant)
                .where(Merchant.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
    accepted = post(case, proposal, json=body)
    assert accepted.status_code == 201
    key = UUID(accepted.json()["id"])
    original = merchant_id(case, key)
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        assert (
            patch(
                case,
                key,
                {"merchant_display_name": "Foreign mutation"},
                other=True,
                ledger=ledger,
            ).status_code
            == 404
        )
        response = case.upload.client.get(
            f"/api/v1/ledgers/{ledger}/transactions/{key}",
            headers={
                "Authorization": "Bearer "
                + case.upload.token_for(subject=str(case.upload.other.user_id))
            },
        )
        assert response.status_code == 404
    assert merchant_id(case, key) == original
    with case.upload.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(Merchant)
                .where(Merchant.ledger_id == case.upload.other.ledger_id)
            )
            == 0
        )
        assert (
            conn.scalar(
                select(func.count())
                .select_from(TransactionItem)
                .where(TransactionItem.ledger_id == case.upload.other.ledger_id)
            )
            == 0
        )


@pytest.mark.parametrize(
    "failure", ["transaction_items", "transaction_item_sources", "correction_events"]
)
def test_accept_failure_rolls_back_merchant_items_and_sources(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], failure: str
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)

    def fail(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith(f"INSERT INTO {failure} "):
            raise RuntimeError("synthetic write failure")

    event.listen(Engine, "after_cursor_execute", fail)
    try:
        response = post(case, proposal, json={**body, "notes": "changed"})
        assert response.status_code == 500 and "synthetic" not in response.text
    finally:
        event.remove(Engine, "after_cursor_execute", fail)
    assert_pending(case, proposal)
    with case.upload.engine.connect() as conn:
        for model in (Merchant, TransactionItem):
            assert (
                conn.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.ledger_id == case.upload.access.ledger_id)
                )
                == 0
            )
        assert conn.scalar(select(func.count()).select_from(TransactionItemSource)) == 0


def test_conflict_path_and_cross_ledger_identity(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    with setup.engine.begin() as conn:
        key, created = get_or_create_merchant_for_ledger(
            connection=conn,
            ledger_id=setup.access.ledger_id,
            display_name="  First Name  ",
        )
        assert key is not None and created
        assert get_or_create_merchant_for_ledger(
            connection=conn,
            ledger_id=setup.access.ledger_id,
            display_name="FIRST\tNAME",
        ) == (key, False)
        other, created = get_or_create_merchant_for_ledger(
            connection=conn, ledger_id=setup.other.ledger_id, display_name="First Name"
        )
        assert other != key and created
        assert get_or_create_merchant_for_ledger(
            connection=conn, ledger_id=setup.access.ledger_id, display_name=" \t"
        ) == (None, False)
        assert (
            conn.scalar(
                select(Merchant.canonical_name).where(
                    Merchant.ledger_id == setup.access.ledger_id, Merchant.id == key
                )
            )
            == "First Name"
        )


def test_concurrent_get_or_create_returns_committed_winner(
    upload_setup: UploadSetup,
) -> None:
    setup = upload_setup
    barrier = Barrier(2)

    def synchronize(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO merchants "):
            barrier.wait(timeout=10)

    def resolve() -> tuple[UUID | None, bool]:
        with setup.engine.begin() as conn:
            return get_or_create_merchant_for_ledger(
                connection=conn,
                ledger_id=setup.access.ledger_id,
                display_name="Concurrent",
            )

    event.listen(setup.engine, "before_cursor_execute", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = pool.submit(resolve), pool.submit(resolve)
            results = [one.result(timeout=15), two.result(timeout=15)]
    finally:
        event.remove(setup.engine, "before_cursor_execute", synchronize)
    assert results[0][0] == results[1][0]
    assert sorted(result[1] for result in results) == [False, True]


def test_backfill_scoped_idempotent_and_bounded(
    upload_setup: UploadSetup, capsys: pytest.CaptureFixture[str]
) -> None:
    setup = upload_setup
    with setup.engine.begin() as conn:
        for access, count in ((setup.access, 501), (setup.other, 1)):
            conn.execute(
                insert(Transaction),
                [
                    dict(
                        id=uuid4(),
                        ledger_id=access.ledger_id,
                        created_by_user_id=access.user_id,
                        direction="outflow",
                        transaction_kind="purchase",
                        amount=Decimal("0"),
                        currency="USD",
                        occurred_on=date(2026, 10, 31),
                        merchant_display_name="Synthetic PRIVATE payee",
                    )
                    for _ in range(count)
                ],
            )
    assert backfill_merchants(
        engine=setup.engine, ledger_id=setup.access.ledger_id
    ) == (501, 1)
    output = capsys.readouterr().out
    assert len(output.splitlines()) == 2 and "PRIVATE" not in output
    assert backfill_merchants(
        engine=setup.engine, ledger_id=setup.access.ledger_id
    ) == (0, 0)
    with setup.engine.connect() as conn:
        assert (
            conn.scalar(
                select(Transaction.merchant_id).where(
                    Transaction.ledger_id == setup.other.ledger_id
                )
            )
            is None
        )
    assert backfill_merchants(engine=setup.engine, ledger_id=None) == (1, 1)
    assert backfill_merchants(engine=setup.engine, ledger_id=None) == (0, 0)


@pytest.mark.parametrize(
    "name",
    [
        "ß" * 255,
        "\ufdfa" * 255,
        "".join(
            Random(19).choices(
                [chr(i) for i in range(0x3300, 0x3358)] + ["\ufdfa", "\ufdfb"], k=255
            )
        ),
    ],
)
def test_unicode_expansion_fits_postgres_identity(
    upload_setup: UploadSetup, name: str
) -> None:
    from app.merchants.service import normalize_merchant_name

    with upload_setup.engine.begin() as conn:
        key, created = get_or_create_merchant_for_ledger(
            connection=conn, ledger_id=upload_setup.access.ledger_id, display_name=name
        )
        assert key is not None and created
        assert conn.scalar(
            select(Merchant.normalized_name).where(
                Merchant.ledger_id == upload_setup.access.ledger_id, Merchant.id == key
            )
        ) == normalize_merchant_name(name)


@pytest.mark.parametrize(
    "extra",
    [
        {"items": [{"item_order": 0, "category_id": None, "user_confirmed": True}]},
        {"merchant_id": str(uuid4())},
    ],
)
def test_client_cannot_supply_derived_fields(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], extra: dict[str, Any]
) -> None:
    case, proposal, body = action_case
    assert post(case, proposal, json=body | extra).status_code == 422
    assert_pending(case, proposal)
    with case.upload.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(Merchant)
                .where(Merchant.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
