"""Real JWT/HTTP tenant fences, atomic confirmation learning and Decimal overrides."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_item_mappings_postgres import patch_item, set_items
from test_proposal_actions_postgres import action_case, post
from test_proposal_validation import TODAY, allocation, candidate

from app.auth.ledger import LedgerAccess
from app.category_preferences.application import (
    apply_category_preferences,
    prepare_preferred_proposal,
)
from app.category_preferences.contracts import PreferenceWrite
from app.category_preferences.service import write_preference
from app.models import (
    AuditEvent,
    Category,
    LedgerMembership,
    Transaction,
    TransactionItem,
    TransactionProposal,
)
from app.models import UserCategoryPreference as Preference
from app.proposals.semantic_contracts import ProposedItem
from app.proposals.validation import ProposalReferences

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]
Case = tuple[ExtractionSetup, UUID, dict[str, Any]]


def category(
    setup: UploadSetup,
    name: str = "Health/Medical",
    *,
    ledger: UUID | None = None,
    active: bool = True,
    direction: str = "outflow",
) -> UUID:
    key = uuid4()
    with setup.engine.begin() as conn:
        existing = conn.scalar(
            select(Category.id).where(
                Category.ledger_id == (ledger or setup.access.ledger_id),
                Category.name == name,
            )
        )
        if existing is not None:
            return existing
        conn.execute(
            insert(Category).values(
                id=key,
                ledger_id=ledger or setup.access.ledger_id,
                name=name,
                direction_scope=direction,
                is_active=active,
            )
        )
    return key


def request(
    setup: UploadSetup,
    method: str,
    key: UUID | str | None = None,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
    **kwargs: Any,
) -> Any:
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}/category-preferences"
        + (f"/{key}" if key else ""),
        headers={
            "Authorization": "Bearer "
            + setup.token_for(subject=str((actor or setup.access).user_id))
        },
        **kwargs,
    )


def preference(setup: UploadSetup, key: UUID, *, concept: str = "skincare") -> Any:
    result = request(
        setup, "POST", json={"concept_key": concept, "preferred_category_id": str(key)}
    )
    assert result.status_code == 201, result.text
    return result.json()


def learned(setup: UploadSetup) -> list[Preference]:
    with Session(setup.engine) as session:
        return list(
            session.scalars(
                select(Preference).where(Preference.ledger_id == setup.access.ledger_id)
            )
        )


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_crud_membership_audit_and_pagination(
    upload_setup: UploadSetup, role: str
) -> None:
    setup = upload_setup
    health = category(setup)
    actor = setup.access
    if role == "editor":
        actor = setup.other
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id, user_id=actor.user_id, role=role
                )
            )
    body = {"concept_key": " ＳＫＩＮＣＡＲＥ ", "preferred_category_id": str(health)}
    created = request(setup, "POST", actor=actor, json=body)
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["concept_key"] == "skincare" and row["source"] == "user"
    assert row["confidence"] == "1.0000" and row["created_by_user_id"] == str(
        actor.user_id
    )
    assert request(setup, "POST", actor=actor, json=body).status_code == 409
    preference(setup, health, concept="eggs")
    page = request(setup, "GET", actor=actor, params={"limit": 1}).json()
    second = request(
        setup, "GET", actor=actor, params={"limit": 1, "after": page["next_after"]}
    ).json()
    assert len(page["preferences"]) == len(second["preferences"]) == 1
    assert (
        page["preferences"][0]["id"] != second["preferences"][0]["id"]
        and second["next_after"] is None
    )
    changed = request(
        setup,
        "PATCH",
        row["id"],
        actor=actor,
        json={**body, "concept_key": "face cream"},
    )
    assert changed.status_code == 200 and changed.json()["concept_key"] == "face cream"
    assert request(setup, "DELETE", row["id"], actor=actor).status_code == 204
    assert request(setup, "PATCH", row["id"], actor=actor, json=body).status_code == 404
    with setup.engine.connect() as conn:
        events = conn.execute(
            select(AuditEvent.event_type, AuditEvent.metadata_json).where(
                AuditEvent.resource_id == UUID(row["id"])
            )
        ).all()
    assert [entry[0] for entry in events] == [
        "category_preference.created",
        "category_preference.updated",
        "category_preference.deleted",
    ]
    assert all(entry[1] is None for entry in events)


@pytest.mark.parametrize("role", [None, "viewer"])
def test_unrelated_and_viewer_access(
    upload_setup: UploadSetup, role: str | None
) -> None:
    setup = upload_setup
    health = category(setup)
    row = preference(setup, health)
    if role:
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=setup.other.user_id,
                    role=role,
                )
            )
    for method, key in [
        ("GET", None),
        ("POST", None),
        ("PATCH", row["id"]),
        ("DELETE", row["id"]),
    ]:
        body: dict[str, Any] = (
            {"json": {"concept_key": "skincare", "preferred_category_id": str(health)}}
            if method in {"POST", "PATCH"}
            else {}
        )
        response = request(setup, method, key, actor=setup.other, **body)
        assert response.status_code == (
            404 if role is None else 200 if method == "GET" else 403
        )
    for method in ("PATCH", "DELETE"):
        body = (
            {"json": {"concept_key": "skincare", "preferred_category_id": str(health)}}
            if method == "PATCH"
            else {}
        )
        assert (
            request(
                setup,
                method,
                row["id"],
                ledger=setup.other.ledger_id,
                actor=setup.other,
                **body,
            ).status_code
            == 404
        )
    assert len(learned(setup)) == 1


@pytest.mark.parametrize("invalid", ["foreign", "inactive", "income", "unknown"])
def test_category_boundary(upload_setup: UploadSetup, invalid: str) -> None:
    setup = upload_setup
    key = (
        category(
            setup,
            ledger=setup.other.ledger_id if invalid == "foreign" else None,
            active=invalid != "inactive",
            direction="inflow" if invalid == "income" else "outflow",
        )
        if invalid != "unknown"
        else uuid4()
    )
    assert (
        request(
            setup,
            "POST",
            json={"concept_key": "skincare", "preferred_category_id": str(key)},
        ).status_code
        == 404
    )
    assert learned(setup) == []


def saved_concepts(
    action_case: Case, count: int = 4
) -> tuple[UploadSetup, dict[str, Any], UUID]:
    case, proposal, body = action_case
    health = category(case.upload)
    set_items(case, proposal, body, [f"Synthetic cream {i}" for i in range(count)])
    with Session(case.upload.engine) as session, session.begin():
        stored = session.get(TransactionProposal, proposal)
        assert stored is not None
        stored.normalized_candidate = {
            **stored.normalized_candidate,
            "items": [
                {**item, "concept_key": "skincare"}
                for item in stored.normalized_candidate["items"]
            ],
        }
    result = post(case, proposal, json=body)
    assert result.status_code == 201, result.text
    with case.upload.engine.connect() as conn:
        assert set(
            conn.scalars(
                select(TransactionItem.concept_key).where(
                    TransactionItem.transaction_id == UUID(result.json()["id"])
                )
            )
        ) == {"skincare"}
    return case.upload, result.json(), health


def test_learning_threshold_reset_recovery_and_distinct_items(
    action_case: Case,
) -> None:
    setup, detail, health = saved_concepts(action_case, 6)
    case = action_case[0]
    ids = [row["id"] for row in detail["items"]]
    assert learned(setup) == []
    for index in range(2):
        assert (
            patch_item(case, detail["id"], ids[index], str(health)).status_code == 200
        )
        assert learned(setup) == []
    assert patch_item(case, detail["id"], ids[1], str(health)).status_code == 200
    assert learned(setup) == []
    assert patch_item(case, detail["id"], ids[2], str(health)).status_code == 200
    row = learned(setup)[0]
    assert (row.source, row.observation_count, row.confidence) == (
        "learned",
        3,
        Decimal("0.7500"),
    )
    assert row.created_by_user_id is None and row.preferred_category_id == health
    other = category(setup, "Personal Care")
    assert patch_item(case, detail["id"], ids[3], str(other)).status_code == 200
    assert learned(setup) == []
    for item in ids[4:]:
        assert patch_item(case, detail["id"], item, str(other)).status_code == 200
    assert learned(setup)[0].preferred_category_id == other
    assert patch_item(case, detail["id"], ids[0], str(other)).status_code == 200
    assert learned(setup)[0].observation_count == 4
    assert learned(setup)[0].confidence == Decimal("0.8000")
    assert patch_item(case, detail["id"], ids[0], None).status_code == 200
    assert learned(setup) == []


def test_explicit_rule_blocks_learning_and_promotes_learned(action_case: Case) -> None:
    setup, detail, health = saved_concepts(action_case)
    case = action_case[0]
    for item in detail["items"][:3]:
        assert (
            patch_item(case, detail["id"], item["id"], str(health)).status_code == 200
        )
    previous_id = learned(setup)[0].id
    explicit = preference(setup, health)
    assert UUID(explicit["id"]) == previous_id
    assert (
        patch_item(case, detail["id"], detail["items"][3]["id"], None).status_code
        == 200
    )
    row = learned(setup)[0]
    assert (
        row.source == "user"
        and row.confidence == Decimal(1)
        and row.preferred_category_id == health
    )


def test_concurrent_confirmations_reach_threshold(action_case: Case) -> None:
    setup, detail, health = saved_concepts(action_case, 3)
    # Distinct parents prevent the existing transaction lock masking ledger races.
    with setup.engine.begin() as conn:
        for item in detail["items"]:
            parent = uuid4()
            conn.execute(
                insert(Transaction).values(
                    id=parent,
                    ledger_id=setup.access.ledger_id,
                    created_by_user_id=setup.access.user_id,
                    direction="outflow",
                    transaction_kind="purchase",
                    amount=Decimal(0),
                    currency="USD",
                    occurred_on=TODAY,
                )
            )
            conn.execute(
                update(TransactionItem)
                .where(
                    TransactionItem.id == UUID(item["id"]),
                    TransactionItem.ledger_id == setup.access.ledger_id,
                )
                .values(transaction_id=parent)
            )
            item["parent"] = str(parent)
    barrier = Barrier(3)

    def confirm(item: dict[str, Any]) -> int:
        barrier.wait(timeout=10)
        return int(
            patch_item(
                action_case[0], item["parent"], item["id"], str(health)
            ).status_code
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(confirm, detail["items"])) == [200] * 3
    assert learned(setup)[0].observation_count == 3


@pytest.mark.parametrize(
    "mode", ["exact", "tax", "missing", "unknown", "over", "foreign", "inactive"]
)
def test_application_and_allocation_invariant(
    upload_setup: UploadSetup, mode: str
) -> None:
    setup = upload_setup
    health, personal = category(setup), category(setup, "Personal Care")
    if mode == "foreign":
        foreign = category(setup, ledger=setup.other.ledger_id)
        with Session(setup.engine) as session:
            write_preference(
                session=session,
                access=setup.other,
                data=PreferenceWrite(
                    concept_key="skincare", preferred_category_id=foreign
                ),
            )
    else:
        preference(setup, health)
    if mode == "inactive":
        with setup.engine.begin() as conn:
            conn.execute(
                update(Category).where(Category.id == health).values(is_active=False)
            )
    refs = ProposalReferences({health: "outflow", personal: "outflow"}, None, ())
    value = candidate(
        "0.3000", [allocation(personal, "0.2000" if mode == "tax" else "0.3000")]
    )
    value = value.model_copy(
        update={
            "items": [
                ProposedItem(
                    description="Synthetic cream",
                    concept_key="skincare",
                    category_id=personal,
                    confidence=Decimal("0.6"),
                    total_amount=None if mode == "missing" else Decimal("0.1000"),
                ),
                ProposedItem(
                    description="Synthetic eggs",
                    category_id=None if mode == "unknown" else personal,
                    confidence=Decimal("0.7"),
                    total_amount=Decimal(
                        "0.1000"
                        if mode == "tax"
                        else "0.2001"
                        if mode == "over"
                        else "0.2000"
                    ),
                ),
            ]
        }
    )
    with setup.engine.connect() as conn, localcontext() as context:
        context.prec = 2
        applied = apply_category_preferences(
            connection=conn, access=setup.access, proposal=value, refs=refs
        )
        normalized = prepare_preferred_proposal(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=refs,
            extraction=None,
            today=TODAY,
        )
    matched = mode not in {"foreign", "inactive"}
    assert applied.items[0].category_id == (health if matched else personal)
    assert applied.items[0].rationale_code == (
        "category_preference" if matched else None
    )
    if mode == "exact":
        assert {a.category_id: a.amount for a in applied.allocations} == {
            health: Decimal("0.1"),
            personal: Decimal("0.2"),
        }
    else:
        assert applied.allocations == value.allocations
    assert sum((a.amount for a in normalized.allocations), Decimal(0)) == Decimal("0.3")
    if mode == "tax":
        assert normalized.allocations[
            -1
        ].category_id is None and normalized.allocations[-1].amount == Decimal("0.1")


def test_v4_published_with_preference_and_original_raw_output(
    extraction_setup: ExtractionSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from test_gemini_extraction import FakeClient
    from test_gemini_semantic import provider

    from app.jobs import evidence

    case = extraction_setup
    health = category(case.upload)
    personal = category(case.upload, "Personal Care")
    preference(case.upload, health)
    payload = {
        "direction": "outflow",
        "transaction_kind": "purchase",
        "occurred_on": None,
        "category_id": str(personal),
        "overall_confidence": "0.9",
        "review_reasons": ["missing_date"],
        "items": [
            {
                "item_index": 0,
                "category_id": str(personal),
                "concept_key": " SKINCARE ",
                "display_name": None,
            }
        ],
    }
    client = FakeClient(json.dumps(payload))
    monkeypatch.setattr(
        evidence,
        "create_semantic_provider",
        lambda: provider(client),
    )
    case.run()
    with Session(case.upload.engine) as session:
        stored = session.scalars(
            select(TransactionProposal).where(
                TransactionProposal.evidence_bundle_id == case.bundle_id
            )
        ).one()
        assert stored.prompt_version == "gemini-semantic-v5"
        assert isinstance(stored.raw_model_output, dict)
        assert stored.raw_model_output["response"] == json.loads(client.payload)
        assert stored.normalized_candidate["items"][0]["concept_key"] == "skincare"
        assert stored.normalized_candidate["items"][0]["category_id"] == str(health)
        assert (
            stored.normalized_candidate["items"][0]["rationale_code"]
            == "category_preference"
        )
        assert learned(case.upload)[0].source == "user"
        proposal_id = stored.id
    response = case.upload.client.get(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}/proposals/{proposal_id}",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(case.upload.access.user_id))
        },
    )
    assert response.status_code == 200
    item = response.json()["candidate"]["items"][0]
    assert item["category_id"] == str(health)
    assert "concept_key" not in item and "rationale_code" not in item


def test_preference_audit_failure_rolls_back(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    health = category(setup)

    def fail_audit(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO audit_events"):
            raise RuntimeError("Synthetic audit failure")

    event.listen(setup.engine, "before_cursor_execute", fail_audit)
    try:
        with Session(setup.engine) as session, pytest.raises(RuntimeError):
            write_preference(
                session=session,
                access=setup.access,
                data=PreferenceWrite(
                    concept_key="skincare", preferred_category_id=health
                ),
            )
    finally:
        event.remove(setup.engine, "before_cursor_execute", fail_audit)
    assert learned(setup) == []


def test_confirmation_learning_failure_rolls_back(
    action_case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.transactions import items as item_service
    from app.transactions.contracts import TransactionItemPatch
    from app.transactions.service import update_transaction_item

    setup, detail, health = saved_concepts(action_case)

    def fail(**kwargs: Any) -> None:
        raise RuntimeError("Synthetic learner failure")

    monkeypatch.setattr(item_service, "learn_category_preferences", fail)
    with Session(setup.engine) as session, pytest.raises(RuntimeError):
        update_transaction_item(
            session=session,
            access=setup.access,
            transaction_id=UUID(detail["id"]),
            item_id=UUID(detail["items"][0]["id"]),
            data=TransactionItemPatch(category_id=health),
        )
    with setup.engine.connect() as conn:
        assert (
            conn.scalar(
                select(TransactionItem.user_confirmed).where(
                    TransactionItem.id == UUID(detail["items"][0]["id"])
                )
            )
            is False
        )
    assert learned(setup) == []


def test_batch_accept_learning_and_replay(action_case: Case) -> None:
    case, proposal, body = action_case
    health = category(case.upload)
    set_items(case, proposal, body, ["Synthetic cream"] * 3)
    with Session(case.upload.engine) as session, session.begin():
        stored = session.get(TransactionProposal, proposal)
        assert stored is not None
        stored.normalized_candidate = {
            **stored.normalized_candidate,
            "items": [
                {**item, "concept_key": "skincare"}
                for item in stored.normalized_candidate["items"]
            ],
        }
    body = {
        **body,
        "items": [{"item_order": i, "category_id": str(health)} for i in range(3)],
    }
    first = post(case, proposal, json=body)
    assert first.status_code == 201, first.text
    row = learned(case.upload)[0]
    assert row.observation_count == 3 and row.confidence == Decimal("0.7500")
    assert post(case, proposal, json=body).status_code == 200
    assert learned(case.upload)[0].updated_at == row.updated_at


def test_foreign_confirmed_items_do_not_count(action_case: Case) -> None:
    setup, detail, health = saved_concepts(action_case, 3)
    foreign_category = category(setup, ledger=setup.other.ledger_id)
    with setup.engine.begin() as conn:
        parent = uuid4()
        conn.execute(
            insert(Transaction).values(
                id=parent,
                ledger_id=setup.other.ledger_id,
                created_by_user_id=setup.other.user_id,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal(0),
                currency="USD",
                occurred_on=TODAY,
            )
        )
        conn.execute(
            insert(TransactionItem),
            [
                dict(
                    id=uuid4(),
                    ledger_id=setup.other.ledger_id,
                    transaction_id=parent,
                    item_order=index,
                    updated_at=datetime.now(UTC) + timedelta(days=1),
                    raw_description="Synthetic foreign cream",
                    concept_key="skincare",
                    category_id=foreign_category,
                    user_confirmed=True,
                )
                for index in range(3)
            ],
        )
    for item in detail["items"][:2]:
        assert (
            patch_item(
                action_case[0], detail["id"], item["id"], str(health)
            ).status_code
            == 200
        )
    assert learned(setup) == []
    assert (
        patch_item(
            action_case[0], detail["id"], detail["items"][2]["id"], str(health)
        ).status_code
        == 200
    )
    assert learned(setup)[0].preferred_category_id == health


def test_user_rule_wins_concurrent_learning(action_case: Case) -> None:
    setup, detail, health = saved_concepts(action_case, 3)
    personal = category(setup, "Personal Care")
    for item in detail["items"][:2]:
        assert (
            patch_item(
                action_case[0], detail["id"], item["id"], str(health)
            ).status_code
            == 200
        )
    barrier = Barrier(2)

    def confirm() -> int:
        barrier.wait(timeout=10)
        return int(
            patch_item(
                action_case[0], detail["id"], detail["items"][2]["id"], str(health)
            ).status_code
        )

    def explicit() -> int:
        barrier.wait(timeout=10)
        return int(
            request(
                setup,
                "POST",
                json={
                    "concept_key": "skincare",
                    "preferred_category_id": str(personal),
                },
            ).status_code
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = pool.submit(confirm), pool.submit(explicit)
        assert left.result(timeout=20) == 200 and right.result(timeout=20) == 201
    row = learned(setup)[0]
    assert (
        row.source == "user"
        and row.preferred_category_id == personal
        and row.confidence == Decimal(1)
    )


@pytest.mark.parametrize("count,amount", [(101, "1"), (2, "0")])
def test_allocation_group_bound_and_zero_items(
    upload_setup: UploadSetup, count: int, amount: str
) -> None:
    setup = upload_setup
    keys = [category(setup, f"Category {index}") for index in range(count)]
    preference(setup, keys[0])
    value = candidate(
        str(Decimal(amount) * count),
        [allocation(keys[0], str(count))] if amount != "0" else [],
    )
    value = value.model_copy(
        update={
            "items": [
                ProposedItem(
                    description=f"Synthetic {index}",
                    category_id=key,
                    concept_key="skincare" if index == 0 else None,
                    total_amount=Decimal(amount),
                    confidence=Decimal(1),
                )
                for index, key in enumerate(keys)
            ]
        }
    )
    refs = ProposalReferences(dict.fromkeys(keys, "outflow"), None, ())
    with setup.engine.connect() as conn:
        result = prepare_preferred_proposal(
            connection=conn,
            access=setup.access,
            proposal=value,
            refs=refs,
            extraction=None,
            today=TODAY,
        )
    assert result.allocations == value.allocations
    assert result.items[0].rationale_code == "category_preference"


def test_text_and_reject_wire_preserve_legacy_items(upload_setup: UploadSetup) -> None:
    from test_semantic import ResultProvider

    setup = upload_setup
    health = category(setup)
    preference(setup, health)
    value = candidate("0.3000", [allocation(health, "0.3000")]).model_copy(
        update={
            "items": [
                ProposedItem(
                    description="Synthetic cream",
                    concept_key="skincare",
                    total_amount=Decimal("0.3000"),
                    category_id=health,
                    confidence=Decimal(1),
                )
            ]
        }
    )
    setup.app.state.semantic_provider = ResultProvider(value)
    headers = {
        "Authorization": "Bearer " + setup.token_for(subject=str(setup.access.user_id))
    }
    base = f"/api/v1/ledgers/{setup.access.ledger_id}/proposals"
    created = setup.client.post(
        base, json={"text": "Synthetic cream $0.30"}, headers=headers
    )
    assert created.status_code == 201, created.text
    proposal_id = created.json()["id"]
    rejected = setup.client.post(f"{base}/{proposal_id}/reject", headers=headers)
    assert rejected.status_code == 200, rejected.text
    for response in (created, rejected):
        item = response.json()["candidate"]["items"][0]
        assert set(item) == {
            "description",
            "display_name",
            "quantity",
            "unit_price",
            "total_amount",
            "category_id",
            "confidence",
            "sources",
        }
        assert item["description"] == "Synthetic cream" and item["category_id"] == str(
            health
        )
    with Session(setup.engine) as session:
        stored = session.get(TransactionProposal, UUID(proposal_id))
        assert stored is not None
        item = stored.normalized_candidate["items"][0]
        assert (
            item["concept_key"] == "skincare"
            and item["rationale_code"] == "category_preference"
        )
