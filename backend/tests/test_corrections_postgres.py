"""Offline real HTTP/JWT proof of atomic correction recording and tenant fencing."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, event, func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_actions_postgres import action_case, assert_pending, post

from app.corrections.service import list_correction_events_for_ledger
from app.models import Category, CorrectionEvent, LedgerMembership, TransactionProposal

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]


def baseline(
    case: ExtractionSetup, proposal: UUID, body: dict[str, Any], *, text: bool = False
) -> None:
    candidate = {
        "transaction": {
            key: value for key, value in body.items() if key != "allocations"
        },
        "allocations": [
            {
                "category_id": None,
                "category_name": "Unclassified",
                "amount": body["amount"],
                "confidence": "1",
            }
        ],
        "needs_review": True,
    }
    with case.upload.engine.begin() as conn:
        conn.execute(
            update(TransactionProposal)
            .where(TransactionProposal.id == proposal)
            .values(
                normalized_candidate=candidate,
                semantic_provider="synthetic",
                semantic_model="synthetic-v1",
                prompt_version="v1",
                raw_model_output={"text": "PRIVATE RAW"},
                raw_user_input="PRIVATE INPUT",
                **(
                    {
                        "origin": "natural_language",
                        "evidence_bundle_id": None,
                        "document_extraction_id": None,
                    }
                    if text
                    else {}
                ),
            )
        )


def events(
    case: ExtractionSetup, transaction_id: UUID, *, other: bool = False
) -> list[CorrectionEvent]:
    with Session(case.upload.engine) as session:
        return list_correction_events_for_ledger(
            access=case.upload.other if other else case.upload.access,
            session=session,
            entity_type="transaction",
            entity_id=transaction_id,
        )


def patch(
    case: ExtractionSetup,
    transaction_id: UUID,
    body: dict[str, Any],
    *,
    other: bool = False,
    ledger: UUID | None = None,
) -> Any:
    actor = case.upload.other if other else case.upload.access
    return case.upload.client.patch(
        f"/api/v1/ledgers/{ledger or case.upload.access.ledger_id}"
        f"/transactions/{transaction_id}",
        headers={
            "Authorization": "Bearer "
            + case.upload.token_for(subject=str(actor.user_id))
        },
        json=body,
    )


@pytest.mark.parametrize("text", [False, True])
def test_accept_no_edits_and_noop_patch(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], text: bool
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body, text=text)
    response = post(case, proposal, json=body)
    assert response.status_code == 201
    key = UUID(response.json()["id"])
    assert events(case, key) == []
    assert (
        patch(
            case,
            key,
            {
                "merchant_display_name": " Reviewed merchant ",
                "allocations": body["allocations"],
            },
        ).status_code
        == 200
    )
    assert events(case, key) == []


@pytest.mark.parametrize("text", [False, True])
@pytest.mark.parametrize("member", [False, True])
def test_accept_two_changes_actor_context_replay_and_scoped_read(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], text: bool, member: bool
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body, text=text)
    actor = case.upload.other if member else case.upload.access
    with Session(case.upload.engine) as session, session.begin():
        category = Category(
            ledger_id=case.upload.access.ledger_id,
            name="Synthetic",
            direction_scope="both",
        )
        session.add(category)
        session.flush()
        category_id = category.id
        if member:
            session.execute(
                insert(LedgerMembership).values(
                    ledger_id=case.upload.access.ledger_id,
                    user_id=actor.user_id,
                    role="editor",
                )
            )
    edited = {
        **body,
        "merchant_display_name": "Correct merchant",
        "allocations": [{"category_id": str(category_id), "amount": body["amount"]}],
    }
    response = post(case, proposal, actor=actor, json=edited)
    assert response.status_code == 201
    key = UUID(response.json()["id"])
    rows = events(case, key)
    assert {r.field_name for r in rows} == {"merchant_display_name", "allocations"}
    assert len(rows) == 2
    by_field = {r.field_name: r for r in rows}
    assert by_field["merchant_display_name"].previous_value == "Reviewed merchant"
    assert by_field["merchant_display_name"].corrected_value == "Correct merchant"
    assert by_field["allocations"].previous_value == [
        {"category_id": None, "amount": "12.3456"}
    ]
    assert by_field["allocations"].corrected_value == [
        {"category_id": str(category_id), "amount": "12.3456"}
    ]
    assert all(
        r.ledger_id == case.upload.access.ledger_id and r.user_id == actor.user_id
        for r in rows
    )
    assert all(r.created_at.utcoffset() is not None for r in rows)
    assert all(
        r.context_json
        == {
            "proposal_id": str(proposal),
            "source": "text" if text else "evidence",
            "semantic_provider": "synthetic",
            "semantic_model": "synthetic-v1",
            "prompt_version": "v1",
        }
        for r in rows
    )
    assert post(case, proposal, actor=actor, json=body).status_code == 200
    assert {r.id for r in events(case, key)} == {r.id for r in rows}
    assert events(case, key, other=True) == []
    assert events(case, uuid4()) == []
    with Session(case.upload.engine) as session:
        first = list_correction_events_for_ledger(
            access=case.upload.access,
            session=session,
            entity_type="transaction",
            entity_id=key,
            limit=1,
        )
        second = list_correction_events_for_ledger(
            access=case.upload.access,
            session=session,
            entity_type="transaction",
            entity_id=key,
            after_id=first[0].id,
            limit=1,
        )
        assert {first[0].id, second[0].id} == {r.id for r in rows}


@pytest.mark.parametrize("member", [False, True])
def test_update_two_fields_noop_and_void(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], member: bool
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body)
    response = post(case, proposal, json=body)
    key = UUID(response.json()["id"])
    if member:
        with case.upload.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=case.upload.access.ledger_id,
                    user_id=case.upload.other.user_id,
                    role="editor",
                )
            )
    edited = {"merchant_display_name": "Changed", "notes": None}
    assert patch(case, key, edited, other=member).status_code == 200
    rows = events(case, key)
    assert len(rows) == 2 and {r.field_name for r in rows} == {
        "merchant_display_name",
        "notes",
    }
    assert all(r.context_json == {"source": "edit"} for r in rows)
    assert all(
        r.user_id
        == (case.upload.other.user_id if member else case.upload.access.user_id)
        for r in rows
    )
    cleared = next(r for r in rows if r.field_name == "notes")
    assert (
        cleared.previous_value == "Reviewed notes" and cleared.corrected_value is None
    )
    assert patch(case, key, edited, other=member).status_code == 200
    headers = {
        "Authorization": "Bearer "
        + case.upload.token_for(subject=str(case.upload.access.user_id))
    }
    assert (
        case.upload.client.post(
            f"/api/v1/ledgers/{case.upload.access.ledger_id}/transactions/{key}/void",
            headers=headers,
        ).status_code
        == 200
    )
    assert patch(case, key, edited, other=member).status_code == 409
    assert {r.id for r in events(case, key)} == {r.id for r in rows}


def test_denied_and_invalid_writes_have_no_corrections(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body)
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        assert (
            post(
                case, proposal, actor=case.upload.other, ledger=ledger, json=body
            ).status_code
            == 404
        )
    invalid = {
        **body,
        "allocations": [{"category_id": str(uuid4()), "amount": body["amount"]}],
    }
    assert post(case, proposal, json=invalid).status_code == 422
    assert_pending(case, proposal)
    key = UUID(post(case, proposal, json=body).json()["id"])
    for ledger in (case.upload.access.ledger_id, case.upload.other.ledger_id):
        assert (
            patch(case, key, {"notes": "Denied"}, other=True, ledger=ledger).status_code
            == 404
        )
    assert events(case, key) == []


@pytest.mark.parametrize("mode", ["accept", "update"])
def test_correction_insert_failure_rolls_back_whole_write(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]], mode: str
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body)
    key = None
    if mode == "update":
        key = UUID(post(case, proposal, json=body).json()["id"])

    def fail(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if (
            context.isinsert
            and context.compiled.statement.table.name == "correction_events"
        ):
            raise RuntimeError("synthetic correction failure")

    # Raise after the actual INSERT so rollback must remove an inserted event too.
    event.listen(Engine, "after_cursor_execute", fail)
    try:
        if key is None:
            response = post(
                case, proposal, json={**body, "merchant_display_name": "Changed"}
            )
        else:
            response = patch(case, key, {"merchant_display_name": "Changed"})
        assert response.status_code == 500 and "synthetic" not in response.text
    finally:
        event.remove(Engine, "after_cursor_execute", fail)
    with Session(case.upload.engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(CorrectionEvent)
                .where(CorrectionEvent.ledger_id == case.upload.access.ledger_id)
            )
            == 0
        )
    if key is None:
        assert_pending(case, proposal)
    else:
        assert (
            patch(
                case, key, {"merchant_display_name": body["merchant_display_name"]}
            ).json()["merchant_display_name"]
            == body["merchant_display_name"]
        )
        assert events(case, key) == []


def test_accept_completes_unknown_fields(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    baseline(case, proposal, body)
    with Session(case.upload.engine) as session, session.begin():
        row = session.get(TransactionProposal, proposal)
        assert row
        candidate = dict(row.normalized_candidate)
        candidate["transaction"] = {
            **candidate["transaction"],
            "amount": None,
            "occurred_on": None,
            "currency": None,
            "direction": None,
        }
        candidate["allocations"] = []
        row.normalized_candidate = candidate
    result = post(case, proposal, json=body)
    assert result.status_code == 201
    changes = events(case, UUID(result.json()["id"]))
    assert {r.field_name for r in changes} == {
        "amount",
        "occurred_on",
        "currency",
        "direction",
        "allocations",
    }
    assert all(
        r.previous_value is None for r in changes if r.field_name != "allocations"
    )
