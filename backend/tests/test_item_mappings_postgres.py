"""Real HTTP/JWT confirmation, tenant, atomicity and competing-writer proofs."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, event, func, insert, select
from sqlalchemy.orm import Session
from test_corrections_postgres import baseline
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_merchants_items_postgres import seed_items
from test_proposal_actions_postgres import action_case, assert_pending, post

from app.auth.ledger import LedgerAccess
from app.merchants.service import (
    get_or_create_merchant_for_ledger,
    normalize_merchant_name,
)
from app.models import (
    AuditEvent,
    Category,
    CorrectionEvent,
    LedgerMembership,
    MerchantItemMapping,
    Transaction,
    TransactionItem,
    TransactionItemSource,
    TransactionProposal,
)
from app.proposals.contracts import ConfirmedProposalItem, ProposalAccept
from app.proposals.service import accept_proposal
from app.transactions.contracts import InvalidTransactionRequest, TransactionCreate

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]
Case = tuple[ExtractionSetup, UUID, dict[str, Any]]


def set_items(
    case: ExtractionSetup,
    proposal: UUID,
    body: dict[str, Any],
    descriptions: list[str],
    *,
    text: bool = False,
) -> None:
    baseline(case, proposal, body, text=text)
    with Session(case.upload.engine) as session, session.begin():
        row = session.get(TransactionProposal, proposal)
        assert row is not None
        row.normalized_candidate = {
            **row.normalized_candidate,
            "items": [
                {
                    "description": description,
                    "category_id": body["allocations"][0]["category_id"],
                    "confidence": "0.75",
                }
                for description in descriptions
            ],
        }


def patch_item(
    case: ExtractionSetup,
    transaction_id: UUID | str,
    item_id: UUID | str,
    category: str | None,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
) -> Any:
    actor = actor or case.upload.access
    return case.upload.client.patch(
        f"/api/v1/ledgers/{ledger or case.upload.access.ledger_id}"
        f"/transactions/{transaction_id}/items/{item_id}",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(actor.user_id))
        },
        json={"category_id": category},
    )


def delete_item(
    case: ExtractionSetup,
    transaction_id: UUID | str,
    item_id: UUID | str,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
) -> Any:
    actor = actor or case.upload.access
    return case.upload.client.delete(
        f"/api/v1/ledgers/{ledger or case.upload.access.ledger_id}"
        f"/transactions/{transaction_id}/items/{item_id}",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(actor.user_id))
        },
    )


def saved_items(case: ExtractionSetup) -> tuple[set[UUID], int]:
    """Item ids in the ledger and how many receipt sources point at them."""
    with Session(case.upload.engine) as session:
        items = set(
            session.scalars(
                select(TransactionItem.id).where(
                    TransactionItem.ledger_id == case.upload.access.ledger_id
                )
            )
        )
        sources = session.scalar(
            select(func.count())
            .select_from(TransactionItemSource)
            .where(TransactionItemSource.transaction_item_id.in_(items))
        )
    return items, sources or 0


def mappings(
    case: ExtractionSetup, ledger: UUID | None = None
) -> list[MerchantItemMapping]:
    with Session(case.upload.engine) as session:
        return list(
            session.scalars(
                select(MerchantItemMapping).where(
                    MerchantItemMapping.ledger_id
                    == (ledger or case.upload.access.ledger_id)
                )
            )
        )


def item_events(case: ExtractionSetup) -> list[CorrectionEvent]:
    with Session(case.upload.engine) as session:
        return list(
            session.scalars(
                select(CorrectionEvent).where(
                    CorrectionEvent.ledger_id == case.upload.access.ledger_id,
                    CorrectionEvent.entity_type == "transaction_item",
                )
            )
        )


def test_legacy_accept_preserves_unconfirmed_items_and_exact_detail(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
    response = post(case, proposal, json=body)
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["allocations"] == body["allocations"]
    assert len(detail["items"]) == 5
    first = detail["items"][0]
    assert set(first) == {
        "id",
        "item_order",
        "raw_description",
        "display_name",
        "quantity",
        "unit_price",
        "total_amount",
        "category_id",
        "user_confirmed",
    }
    assert first["quantity"] == first["unit_price"] == "0.3333"
    assert first["total_amount"] == "999.9999"
    assert [item["item_order"] for item in detail["items"]] == list(range(5))
    assert all(not item["user_confirmed"] for item in detail["items"])
    assert all(item["category_id"] is None for item in detail["items"][1:])
    get = case.upload.client.get(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/transactions/{detail['id']}",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(case.upload.access.user_id))
        },
    )
    assert get.status_code == 200 and get.json() == detail
    assert mappings(case) == [] and item_events(case) == []


@pytest.mark.parametrize("member", [False, True])
def test_accept_only_selected_items_and_replay_is_idempotent(
    action_case: Case, member: bool
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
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
    accepted = {
        **body,
        "items": [
            {"item_order": 0, "category_id": body["allocations"][0]["category_id"]},
            {"item_order": 4, "category_id": None},
        ],
    }
    response = post(case, proposal, actor=actor, json=accepted)
    assert response.status_code == 201, response.text
    detail = response.json()
    assert [row["user_confirmed"] for row in detail["items"]] == [
        True,
        False,
        False,
        False,
        True,
    ]
    learned = mappings(case)
    assert len(learned) == 2
    assert all(
        row.observation_count == row.agreeing_observation_count == 1 for row in learned
    )
    assert all(
        row.correction_count == 0 and row.confidence == Decimal("0.5000")
        for row in learned
    )
    assert {row.preferred_category_id for row in learned} == {
        UUID(body["allocations"][0]["category_id"]),
        None,
    }
    assert all(
        row.first_seen_at.utcoffset() is not None
        and row.last_seen_at >= row.first_seen_at
        for row in learned
    )
    assert item_events(case) == []
    retry = post(
        case,
        proposal,
        actor=actor,
        json={**body, "items": [{"item_order": 3, "category_id": None}]},
    )
    assert retry.status_code == 200 and retry.json() == detail
    assert all(row.observation_count == 1 for row in mappings(case))


@pytest.mark.parametrize(
    "invalid", ["unknown_order", "duplicate", "foreign", "inactive", "unknown_category"]
)
def test_invalid_accept_confirmation_is_atomic(action_case: Case, invalid: str) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
    chosen = body["allocations"][0]["category_id"]
    if invalid in {"foreign", "inactive"}:
        with case.upload.engine.connect() as conn:
            chosen = str(
                conn.scalar(select(Category.id).where(Category.name == invalid.title()))
            )
    if invalid == "unknown_category":
        chosen = str(uuid4())
    confirmations = [
        {"item_order": 7 if invalid == "unknown_order" else 0, "category_id": chosen}
    ]
    if invalid == "duplicate":
        confirmations *= 2
    response = post(case, proposal, json={**body, "items": confirmations})
    assert response.status_code == 422, response.text
    assert_pending(case, proposal)
    assert mappings(case) == []


def test_service_revalidates_constructed_negative_item_order(action_case: Case) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic item"])
    confirmation = ConfirmedProposalItem.model_construct(
        item_order=-1, category_id=None
    )
    with (
        Session(case.upload.engine) as session,
        pytest.raises(InvalidTransactionRequest),
    ):
        accept_proposal(
            session=session,
            access=case.upload.access,
            proposal_id=proposal,
            data=TransactionCreate.model_validate(body),
            items=[confirmation],
        )
    assert_pending(case, proposal)
    assert mappings(case) == []


def test_counts_follow_explicit_agreement_changes_and_idempotent_reconfirmation(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["  ＳＴＲＡＳＳＥ\tＥＧＧＳ ", "Straße eggs"])
    accepted = post(case, proposal, json=body)
    assert accepted.status_code == 201
    detail = accepted.json()
    category = body["allocations"][0]["category_id"]
    one, two = [item["id"] for item in detail["items"]]
    assert patch_item(case, detail["id"], one, category).status_code == 200
    first = mappings(case)[0]
    assert first.normalized_descriptor_key == "strasse eggs"
    assert (
        first.observation_count,
        first.correction_count,
        first.agreeing_observation_count,
        first.confidence,
    ) == (1, 0, 1, Decimal("0.5000"))
    assert item_events(case) == []
    assert patch_item(case, detail["id"], one, category).status_code == 200
    same = mappings(case)[0]
    assert same.observation_count == 1 and same.last_seen_at == first.last_seen_at
    assert patch_item(case, detail["id"], two, category).status_code == 200
    agreeing = mappings(case)[0]
    assert (
        agreeing.observation_count,
        agreeing.correction_count,
        agreeing.agreeing_observation_count,
        agreeing.confidence,
    ) == (2, 0, 2, Decimal("0.6667"))
    changed = patch_item(case, detail["id"], one, None)
    assert changed.status_code == 200, changed.text
    assert changed.json()["allocations"] == detail["allocations"]
    correction = mappings(case)[0]
    assert correction.preferred_category_id is None
    assert (
        correction.observation_count,
        correction.correction_count,
        correction.agreeing_observation_count,
        correction.confidence,
    ) == (3, 1, 1, Decimal("0.5000"))
    recorded = item_events(case)
    assert len(recorded) == 1
    assert recorded[0].entity_id == UUID(one)
    assert recorded[0].field_name == "category_id"
    assert (
        recorded[0].previous_value == category and recorded[0].corrected_value is None
    )
    assert recorded[0].user_id == case.upload.access.user_id
    assert patch_item(case, detail["id"], one, None).status_code == 200
    assert mappings(case)[0].observation_count == 3 and len(item_events(case)) == 1


@pytest.mark.parametrize("merchant", [False, True])
def test_accept_category_correction_and_no_merchant_still_confirm(
    action_case: Case, merchant: bool
) -> None:
    case, proposal, body = action_case
    body = {
        **body,
        "merchant_display_name": body["merchant_display_name"] if merchant else None,
    }
    set_items(case, proposal, body, ["Synthetic item"])
    accepted = post(
        case, proposal, json={**body, "items": [{"item_order": 0, "category_id": None}]}
    )
    assert accepted.status_code == 201, accepted.text
    item = accepted.json()["items"][0]
    assert item["user_confirmed"] and item["category_id"] is None
    if merchant:
        learned = mappings(case)[0]
        assert learned.preferred_category_id is None
        assert learned.observation_count == 1 and learned.correction_count == 0
    else:
        assert mappings(case) == []
    rows = item_events(case)
    assert len(rows) == 1 and rows[0].entity_id == UUID(item["id"])
    assert rows[0].previous_value == body["allocations"][0]["category_id"]
    assert rows[0].corrected_value is None
    edited = patch_item(
        case, accepted.json()["id"], item["id"], body["allocations"][0]["category_id"]
    )
    assert edited.status_code == 200
    if merchant:
        assert mappings(case)[0].observation_count == 2
        assert mappings(case)[0].correction_count == 1
    else:
        assert mappings(case) == []


@pytest.mark.parametrize("member", [False, True])
def test_patch_owner_or_editor_can_choose_active_nonallocation_category(
    action_case: Case, member: bool
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic item"])
    response = post(case, proposal, json=body)
    detail = response.json()
    actor = case.upload.other if member else case.upload.access
    with Session(case.upload.engine) as session, session.begin():
        category = Category(
            ledger_id=case.upload.access.ledger_id,
            name="Item enrichment only",
            direction_scope="inflow",
        )
        session.add(category)
        session.flush()
        chosen = str(category.id)
        if member:
            session.execute(
                insert(LedgerMembership).values(
                    ledger_id=case.upload.access.ledger_id,
                    user_id=actor.user_id,
                    role="editor",
                )
            )
    edited = patch_item(
        case, detail["id"], detail["items"][0]["id"], chosen, actor=actor
    )
    assert edited.status_code == 200, edited.text
    assert edited.headers["Cache-Control"] == "no-store"
    assert edited.json()["items"][0]["category_id"] == chosen
    assert edited.json()["items"][0]["user_confirmed"]
    assert edited.json()["allocations"] == detail["allocations"]
    assert item_events(case)[0].user_id == actor.user_id


def test_patch_denies_foreign_viewer_missing_and_voided_targets(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic item"])
    detail = post(case, proposal, json=body).json()
    item = detail["items"][0]["id"]
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        response = patch_item(
            case, detail["id"], item, None, actor=case.upload.other, ledger=ledger
        )
        assert response.status_code == 404
    assert patch_item(case, detail["id"], uuid4(), None).status_code == 404
    assert patch_item(case, uuid4(), item, None).status_code == 404
    with case.upload.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=case.upload.access.ledger_id,
                user_id=case.upload.other.user_id,
                role="viewer",
            )
        )
    assert (
        patch_item(case, detail["id"], item, None, actor=case.upload.other).status_code
        == 403
    )
    voided = case.upload.client.post(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/transactions/{detail['id']}/void",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(case.upload.access.user_id))
        },
    )
    assert voided.status_code == 200
    assert patch_item(case, detail["id"], item, None).status_code == 409
    assert mappings(case) == [] and item_events(case) == []


@pytest.mark.parametrize("member", [False, True])
def test_delete_item_removes_it_and_its_sources_but_keeps_the_money(
    action_case: Case, member: bool
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
    detail = post(case, proposal, json=body).json()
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
    sourced = detail["items"][0]
    assert saved_items(case)[1] == 1
    response = delete_item(case, detail["id"], sourced["id"], actor=actor)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    after = response.json()
    assert [item["id"] for item in after["items"]] == [
        item["id"] for item in detail["items"][1:]
    ]
    assert after["amount"] == detail["amount"]
    assert after["allocations"] == detail["allocations"]
    assert saved_items(case) == ({UUID(item["id"]) for item in after["items"]}, 0)
    events = item_events(case)
    assert [
        (e.entity_id, e.field_name, e.previous_value, e.corrected_value) for e in events
    ] == [(UUID(sourced["id"]), "deleted", False, True)]
    assert events[0].user_id == actor.user_id
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(func.count()).where(
                    AuditEvent.resource_id == UUID(detail["id"]),
                    AuditEvent.event_type == "transaction.updated",
                )
            )
            == 1
        )
    assert delete_item(case, detail["id"], sourced["id"]).status_code == 404


def test_delete_item_denies_foreign_viewer_missing_and_voided_targets(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic item"])
    detail = post(case, proposal, json=body).json()
    item = detail["items"][0]["id"]
    before = saved_items(case)
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        response = delete_item(
            case, detail["id"], item, actor=case.upload.other, ledger=ledger
        )
        assert response.status_code == 404
    assert delete_item(case, detail["id"], uuid4()).status_code == 404
    assert delete_item(case, uuid4(), item).status_code == 404
    with case.upload.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=case.upload.access.ledger_id,
                user_id=case.upload.other.user_id,
                role="viewer",
            )
        )
    assert (
        delete_item(case, detail["id"], item, actor=case.upload.other).status_code
        == 403
    )
    voided = case.upload.client.post(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/transactions/{detail['id']}/void",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(case.upload.access.user_id))
        },
    )
    assert voided.status_code == 200
    assert delete_item(case, detail["id"], item).status_code == 409
    assert saved_items(case) == before and item_events(case) == []


@pytest.mark.parametrize("invalid", ["foreign", "inactive", "unknown"])
def test_patch_rejects_invalid_categories_without_confirmation(
    action_case: Case, invalid: str
) -> None:
    case, proposal, body = action_case
    seed_items(case, proposal, body)
    detail = post(case, proposal, json=body).json()
    chosen = uuid4()
    if invalid != "unknown":
        with case.upload.engine.connect() as conn:
            chosen = conn.execute(
                select(Category.id).where(Category.name == invalid.title())
            ).scalar_one()
    response = patch_item(case, detail["id"], detail["items"][0]["id"], str(chosen))
    assert response.status_code == 422, response.text
    assert mappings(case) == [] and item_events(case) == []
    with case.upload.engine.connect() as conn:
        assert not conn.scalar(
            select(TransactionItem.user_confirmed).where(
                TransactionItem.id == UUID(detail["items"][0]["id"])
            )
        )


@pytest.mark.parametrize("path", ["accept", "patch"])
@pytest.mark.parametrize("failure", ["merchant_item_mappings", "correction_events"])
def test_learning_or_event_failure_rolls_back_confirmation(
    action_case: Case, path: str, failure: str
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic item"])
    detail = post(case, proposal, json=body).json() if path == "patch" else None

    def fail(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith(f"INSERT INTO {failure} "):
            raise RuntimeError("synthetic private failure")

    event.listen(Engine, "after_cursor_execute", fail)
    try:
        if detail is None:
            response = post(
                case,
                proposal,
                json={**body, "items": [{"item_order": 0, "category_id": None}]},
            )
        else:
            response = patch_item(case, detail["id"], detail["items"][0]["id"], None)
        assert response.status_code == 500 and "synthetic" not in response.text
    finally:
        event.remove(Engine, "after_cursor_execute", fail)
    assert mappings(case) == [] and item_events(case) == []
    if detail is None:
        assert_pending(case, proposal)
    else:
        with case.upload.engine.connect() as conn:
            row = conn.execute(
                select(
                    TransactionItem.user_confirmed, TransactionItem.category_id
                ).where(TransactionItem.id == UUID(detail["items"][0]["id"]))
            ).one()
            assert not row.user_confirmed and row.category_id == UUID(
                body["allocations"][0]["category_id"]
            )


def test_same_merchant_descriptor_names_remain_ledger_specific(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Same item"], text=True)
    other_proposal = uuid4()
    with Session(case.upload.engine) as session, session.begin():
        original = session.get(TransactionProposal, proposal)
        assert original is not None
        category = Category(
            ledger_id=case.upload.other.ledger_id,
            name="Other allocation",
            direction_scope="both",
        )
        session.add(category)
        session.flush()
        other_category = str(category.id)
        session.add(
            TransactionProposal(
                id=other_proposal,
                ledger_id=case.upload.other.ledger_id,
                origin="natural_language",
                status="pending",
                normalized_candidate=original.normalized_candidate,
            )
        )
    one = post(
        case, proposal, json={**body, "items": [{"item_order": 0, "category_id": None}]}
    )
    other_body = {
        **body,
        "allocations": [{"category_id": other_category, "amount": body["amount"]}],
        "items": [{"item_order": 0, "category_id": other_category}],
    }
    two = post(
        case,
        other_proposal,
        actor=case.upload.other,
        ledger=case.upload.other.ledger_id,
        json=other_body,
    )
    assert one.status_code == two.status_code == 201
    first, second = mappings(case)[0], mappings(case, case.upload.other.ledger_id)[0]
    assert first.merchant_id != second.merchant_id
    assert (
        first.normalized_descriptor_key
        == second.normalized_descriptor_key
        == "same item"
    )
    assert first.preferred_category_id is None and second.preferred_category_id == UUID(
        other_category
    )
    assert first.observation_count == second.observation_count == 1
    denied = patch_item(case, one.json()["id"], two.json()["items"][0]["id"], None)
    assert denied.status_code == 404
    assert mappings(case, case.upload.other.ledger_id)[0].observation_count == 1


def test_full_unicode_normalization_preserves_expanded_descriptor(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    description = "ß" * 1024
    set_items(case, proposal, body, [description])
    response = post(
        case, proposal, json={**body, "items": [{"item_order": 0, "category_id": None}]}
    )
    assert response.status_code == 201, response.text
    assert mappings(case)[0].normalized_descriptor_key == normalize_merchant_name(
        description
    )


def test_maximum_item_list_uses_bounded_mapping_reads(action_case: Case) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, [f"Synthetic item {index}" for index in range(500)])
    mapping_reads = 0

    def count_reads(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal mapping_reads
        if (
            statement.startswith("SELECT ")
            and "FROM merchant_item_mappings" in statement
        ):
            mapping_reads += 1

    event.listen(Engine, "after_cursor_execute", count_reads)
    try:
        response = post(
            case,
            proposal,
            json={
                **body,
                "items": [
                    {
                        "item_order": index,
                        "category_id": body["allocations"][0]["category_id"],
                    }
                    for index in range(500)
                ],
            },
        )
    finally:
        event.remove(Engine, "after_cursor_execute", count_reads)
    assert response.status_code == 201, response.text
    assert len(response.json()["items"]) == len(mappings(case)) == 500
    assert mapping_reads <= 2


def test_competing_accepts_do_not_deadlock_or_lose_observations(
    action_case: Case,
) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Concurrent item"], text=True)
    other_proposal = uuid4()
    with Session(case.upload.engine) as session, session.begin():
        original = session.get(TransactionProposal, proposal)
        assert original is not None
        session.add(
            TransactionProposal(
                id=other_proposal,
                ledger_id=case.upload.access.ledger_id,
                origin="natural_language",
                status="pending",
                normalized_candidate=original.normalized_candidate,
            )
        )
        get_or_create_merchant_for_ledger(
            connection=session.connection(),
            ledger_id=case.upload.access.ledger_id,
            display_name=body["merchant_display_name"],
        )
    gate = Barrier(2)

    def synchronize(
        conn: Connection,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "FROM ledgers" in statement and "FOR NO KEY UPDATE" in statement:
            gate.wait(timeout=10)

    data = ProposalAccept.model_validate(
        {**body, "items": [{"item_order": 0, "category_id": None}]}
    )

    def accept(key: UUID) -> bool:
        with Session(case.upload.engine) as session:
            _, created = accept_proposal(
                session=session,
                access=case.upload.access,
                proposal_id=key,
                data=TransactionCreate.model_validate(
                    data.model_dump(exclude={"items"})
                ),
                items=data.items,
            )
            return created

    event.listen(case.upload.engine, "before_cursor_execute", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = (
                pool.submit(accept, proposal),
                pool.submit(accept, other_proposal),
            )
            assert one.result(timeout=20) and two.result(timeout=20)
    finally:
        event.remove(case.upload.engine, "before_cursor_execute", synchronize)
    learned = mappings(case)
    assert len(learned) == 1
    assert learned[0].observation_count == learned[0].agreeing_observation_count == 2
    assert learned[0].correction_count == 0 and learned[0].confidence == Decimal(
        "0.6667"
    )
    with case.upload.engine.connect() as conn:
        assert (
            conn.scalar(
                select(func.count())
                .select_from(Transaction)
                .where(Transaction.ledger_id == case.upload.access.ledger_id)
            )
            == 2
        )


@pytest.mark.parametrize("existing", [False, True])
def test_digest_collision_refuses_confirmation_and_rolls_back(
    action_case: Case, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    from hashlib import sha256

    from app.merchants import items as learning

    case, proposal, body = action_case
    set_items(case, proposal, body, ["collision-one", "collision-two"])
    if existing:
        accepted = post(case, proposal, json=body)
        assert accepted.status_code == 201
        detail = accepted.json()
        first = patch_item(case, detail["id"], detail["items"][0]["id"], None)
        assert first.status_code == 200
    monkeypatch.setattr(learning, "sha256", lambda value: sha256(b"collision-one"))
    if existing:
        response = patch_item(case, detail["id"], detail["items"][1]["id"], None)
        assert response.status_code == 409
        learned = mappings(case)
        assert len(learned) == 1 and learned[0].observation_count == 1
        with Session(case.upload.engine) as session:
            item = session.get(TransactionItem, UUID(detail["items"][1]["id"]))
            assert item is not None and not item.user_confirmed
            assert item.category_id == UUID(body["allocations"][0]["category_id"])
            assert (
                session.scalar(select(func.count()).select_from(CorrectionEvent)) == 1
            )
    else:
        response = post(
            case,
            proposal,
            json={
                **body,
                "items": [
                    {"item_order": 0, "category_id": None},
                    {"item_order": 1, "category_id": None},
                ],
            },
        )
        assert response.status_code == 409
        assert_pending(case, proposal)
        assert mappings(case) == []


@pytest.mark.parametrize("amount", [12, 12.3456, True])
def test_accept_still_rejects_numeric_money(action_case: Case, amount: Any) -> None:
    case, proposal, body = action_case
    set_items(case, proposal, body, ["Synthetic"])
    response = post(
        case,
        proposal,
        json={
            **body,
            "amount": amount,
            "items": [
                {"item_order": 0, "category_id": None},
            ],
        },
    )
    assert response.status_code == 422
    assert_pending(case, proposal)
