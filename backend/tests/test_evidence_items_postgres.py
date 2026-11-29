"""Receipt items: saved items once saved, otherwise as read; ledger scoped."""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import insert, select
from sqlalchemy.orm import Session
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import upload_setup
from test_extraction_jobs_postgres import ExtractionSetup, extraction_setup
from test_proposal_actions_postgres import action_case, post

from app.auth.ledger import LedgerAccess
from app.extraction.contracts import DocumentExtraction
from app.extraction.service import get_latest_extraction_for_bundle
from app.models import Category, LedgerMembership, TransactionProposal

__all__ = ["upload_setup", "job_runtime", "extraction_setup", "action_case"]


def get_items(
    case: ExtractionSetup,
    bundle: UUID | None = None,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
) -> Any:
    setup = case.upload
    actor = actor or setup.access
    return setup.client.get(
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}"
        f"/evidence/bundles/{bundle or case.bundle_id}/items",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
    )


def read_items(case: ExtractionSetup) -> tuple[str | None, list[dict[str, Any]]]:
    with Session(case.upload.engine) as session:
        stored = get_latest_extraction_for_bundle(
            session=session,
            ledger_id=case.upload.access.ledger_id,
            bundle_id=case.bundle_id,
        )
        assert stored
        extraction = DocumentExtraction.model_validate(stored.normalized_output)
    return (
        extraction.total.value.currency if extraction.total else None,
        [
            {
                "description": item.raw_description,
                "display_name": None,
                "quantity": None
                if item.quantity is None
                else format(item.quantity, "f"),
                "unit_price": (
                    None if item.unit_price is None else format(item.unit_price, "f")
                ),
                "total_amount": (
                    None
                    if item.total_amount is None
                    else format(item.total_amount, "f")
                ),
                "category_name": None,
            }
            for item in extraction.items
        ],
    )


def test_unprocessed_receipt_has_no_items(extraction_setup: ExtractionSetup) -> None:
    response = get_items(extraction_setup)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "source": "none",
        "transaction_id": None,
        "currency": None,
        "items": [],
    }


def test_receipt_items_follow_save_and_void(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, proposal, body = action_case
    currency, expected = read_items(case)
    assert expected, "fixture must read items off the receipt"
    pending = get_items(case)
    assert pending.status_code == 200, pending.text
    assert pending.json() == {
        "source": "read",
        "transaction_id": None,
        "currency": currency,
        "items": expected,
    }

    with Session(case.upload.engine) as session:
        groceries = session.scalar(
            select(Category).where(
                Category.ledger_id == case.upload.access.ledger_id,
                Category.name != "Unclassified",
                Category.is_active,
            )
        )
        assert groceries
        category_id, category_name = groceries.id, groceries.name
        stored = session.get(TransactionProposal, proposal)
        assert stored is not None
        # Saving keeps the reviewed interpretation, which can differ from the read.
        stored.normalized_candidate = {
            **stored.normalized_candidate,
            "items": [
                {
                    "description": "WT SYNTH APPLES",
                    "display_name": "Synthetic apples",
                    "quantity": "1.2345",
                    "total_amount": "0.0001",
                    "confidence": "0.9",
                },
                {"description": "Synthetic unknown line", "confidence": "0.4"},
            ],
        }
        session.commit()
    accepted = post(
        case,
        proposal,
        json={**body, "items": [{"item_order": 0, "category_id": str(category_id)}]},
    )
    assert accepted.status_code == 201, accepted.text
    transaction_id = accepted.json()["id"]
    assert [
        (item["raw_description"], item["display_name"])
        for item in accepted.json()["items"]
    ] == [("WT SYNTH APPLES", "Synthetic apples"), ("Synthetic unknown line", None)]
    saved = get_items(case).json()
    assert saved == {
        "source": "saved",
        "transaction_id": transaction_id,
        "currency": body["currency"],
        "items": [
            {
                "description": "WT SYNTH APPLES",
                "display_name": "Synthetic apples",
                "quantity": "1.2345",
                "unit_price": None,
                "total_amount": "0.0001",
                "category_name": category_name,
            },
            {
                "description": "Synthetic unknown line",
                "display_name": None,
                "quantity": None,
                "unit_price": None,
                "total_amount": None,
                "category_name": None,
            },
        ],
    }

    headers = {
        "Authorization": "Bearer "
        + case.upload.token_for(subject=str(case.upload.access.user_id))
    }
    voided = case.upload.client.post(
        f"/api/v1/ledgers/{case.upload.access.ledger_id}"
        f"/transactions/{transaction_id}/void",
        headers=headers,
    )
    assert voided.status_code == 200, voided.text
    assert get_items(case).json()["source"] == "read"


def test_receipt_items_are_ledger_scoped(
    action_case: tuple[ExtractionSetup, UUID, dict[str, Any]],
) -> None:
    case, _, _ = action_case
    other = case.upload.other
    for actor, ledger, bundle in [
        (other, case.upload.access.ledger_id, case.bundle_id),
        (other, other.ledger_id, case.bundle_id),
        (case.upload.access, case.upload.access.ledger_id, uuid4()),
    ]:
        response = get_items(case, bundle, actor=actor, ledger=ledger)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    with case.upload.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=case.upload.access.ledger_id,
                user_id=other.user_id,
                role="viewer",
            )
        )
    allowed = get_items(case, actor=other)
    assert allowed.status_code == 200 and allowed.json()["source"] == "read"
