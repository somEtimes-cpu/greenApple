"""JWT-authorized text creation, fresh publication fences, and private errors."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from google.genai import errors
from sqlalchemy import delete, event, func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_gemini_extraction import FakeClient
from test_gemini_semantic import provider
from test_text_grounding import wire

from app.auth.ledger import LedgerAccess
from app.categories.defaults import seed_default_categories
from app.models import (
    Category,
    Ledger,
    LedgerMembership,
    Transaction,
    TransactionEvidence,
    TransactionProposal,
)
from app.proposals import http as proposal_http

__all__ = ["upload_setup"]


def post(
    setup: UploadSetup,
    *,
    actor: LedgerAccess | None = None,
    ledger: UUID | None = None,
    **kwargs: Any,
) -> Any:
    actor = actor or setup.access
    return setup.client.post(
        f"/api/v1/ledgers/{ledger or setup.access.ledger_id}/proposals",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **({"json": {"text": "paid 18.0010 cash for lunch at Panera"}} | kwargs),
    )


def counts(setup: UploadSetup) -> tuple[int, int]:
    with Session(setup.engine) as session:
        proposals, transactions = (
            session.scalar(select(func.count()).select_from(model)) or 0
            for model in (TransactionProposal, Transaction)
        )
        return proposals, transactions


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_create_review_then_explicit_accept_only(
    upload_setup: UploadSetup, role: str, caplog: pytest.LogCaptureFixture
) -> None:
    setup = upload_setup
    actor = setup.access
    with Session(setup.engine) as session, session.begin():
        seed_default_categories(
            session=session, user_id=actor.user_id, ledger_id=actor.ledger_id
        )
        unclassified = session.scalar(
            select(Category.id).where(
                Category.ledger_id == actor.ledger_id, Category.name == "Unclassified"
            )
        )
        if role == "editor":
            actor = setup.other
            session.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id, user_id=actor.user_id, role=role
                )
            )
    fake = FakeClient(wire(merchant_display_name="Panera"))
    setup.app.state.semantic_provider = provider(fake)
    response = post(setup, actor=actor)
    assert response.status_code == 201, response.text
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["status"] == "pending" and body["requires_review"]
    assert body["origin"] == "natural_language" and body["evidence_bundle_id"] is None
    assert body["candidate"]["transaction"]["amount"] == "18.0010"
    assert body["candidate"]["transaction"]["occurred_on"] is None
    assert "missing_date" in body["candidate"]["review_reasons"]
    assert (
        "raw_user_input" not in response.text
        and "raw_model_output" not in response.text
    )
    assert counts(setup) == (1, 0)
    with Session(setup.engine) as session:
        row = session.get(TransactionProposal, UUID(body["id"]))
        assert row and row.raw_user_input == "paid 18.0010 cash for lunch at Panera"
        assert (
            row.document_extraction_id is None
            and row.prompt_version == "gemini-text-v2"
        )
        assert isinstance(row.raw_model_output, dict)
        assert row.raw_model_output["response"]["amount_candidate_index"] == 0
    headers = {"Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))}
    accepted = setup.client.post(
        f"/api/v1/ledgers/{setup.access.ledger_id}/proposals/{body['id']}/accept",
        headers=headers,
        json={
            "direction": "outflow",
            "transaction_kind": "purchase",
            "amount": "18.0010",
            "currency": "USD",
            "occurred_on": "2026-10-21",
            "allocations": [{"category_id": str(unclassified), "amount": "18.0010"}],
        },
    )
    assert accepted.status_code == 201, accepted.text
    assert counts(setup) == (1, 1)
    with Session(setup.engine) as session:
        assert (
            session.scalar(select(func.count()).select_from(TransactionEvidence)) == 0
        )
    assert "paid 18.0010" not in caplog.text


def test_authorization_before_body_or_provider(upload_setup: UploadSetup) -> None:
    setup = upload_setup
    fake = FakeClient(wire())
    setup.app.state.semantic_provider = provider(fake)
    unrelated = post(setup, actor=setup.other, json={"invalid": True})
    absent = post(setup, actor=setup.other, ledger=uuid4(), json={"invalid": True})
    assert unrelated.status_code == absent.status_code == 404
    assert unrelated.json() == absent.json()
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == setup.access.ledger_id)
            .values(role="viewer")
        )
    assert post(setup, json={"invalid": True}).status_code == 403
    assert (
        setup.client.post(
            f"/api/v1/ledgers/{setup.access.ledger_id}/proposals"
        ).status_code
        == 401
    )
    assert counts(setup) == (0, 0) and fake.calls == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"text": ""},
        {"text": "   "},
        {"text": None},
        {"text": 18},
        {"text": "a" * 4001},
        {"text": "PRIVATE\x00"},
        {"text": "paid 18", "ledger_id": "PRIVATE"},
    ],
)
def test_invalid_input_private_and_no_calls(
    upload_setup: UploadSetup, payload: Any, caplog: pytest.LogCaptureFixture
) -> None:
    setup = upload_setup
    fake = FakeClient(wire())
    setup.app.state.semantic_provider = provider(fake)
    response = post(setup, json=payload)
    assert response.status_code == 422
    assert "PRIVATE" not in response.text + caplog.text
    assert counts(setup) == (0, 0) and fake.calls == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (errors.APIError(429, {"error": {"message": "PRIVATE PROVIDER"}}), 503),
        (TimeoutError("PRIVATE PROVIDER"), 503),
        (RuntimeError("PRIVATE PROVIDER"), 502),
    ],
)
def test_failures_are_private_and_leave_no_rows(
    upload_setup: UploadSetup,
    error: Exception,
    expected: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = upload_setup
    setup.app.state.semantic_provider = provider(FakeClient(error=error))
    response = post(setup)
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"
    if expected == 503:
        assert response.headers["Retry-After"] == "1"
    assert "PRIVATE" not in response.text + caplog.text
    assert counts(setup) == (0, 0)


@pytest.mark.parametrize("revoke", [True, False])
def test_membership_change_during_model_call_blocks_publication(
    upload_setup: UploadSetup, revoke: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup
    fake = FakeClient(wire())
    original = fake.aio.models.generate_content

    async def changed(**kwargs: Any) -> Any:
        with setup.engine.begin() as connection:
            target = LedgerMembership.ledger_id == setup.access.ledger_id
            connection.execute(
                delete(LedgerMembership).where(target)
                if revoke
                else update(LedgerMembership).where(target).values(role="viewer")
            )
        return await original(**kwargs)

    monkeypatch.setattr(fake.aio.models, "generate_content", changed)
    setup.app.state.semantic_provider = provider(fake)
    assert post(setup).status_code == (404 if revoke else 403)
    assert counts(setup) == (0, 0)


def test_timezone_date_and_no_connection_during_call(
    upload_setup: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = upload_setup

    class Clock:
        @staticmethod
        def now(tz: Any) -> datetime:
            return datetime(2026, 10, 22, 1, tzinfo=UTC)

    monkeypatch.setattr(proposal_http, "datetime", Clock)
    with setup.engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == setup.access.ledger_id)
            .values(timezone="America/Chicago", base_currency="CAD")
        )
    checked_out = 0

    def checkout(*args: Any) -> None:
        nonlocal checked_out
        checked_out += 1

    def checkin(*args: Any) -> None:
        nonlocal checked_out
        checked_out -= 1

    fake = FakeClient(wire(occurred_on="2026-10-20"))
    original = fake.aio.models.generate_content

    async def check(**kwargs: Any) -> Any:
        assert checked_out == 0
        return await original(**kwargs)

    monkeypatch.setattr(fake.aio.models, "generate_content", check)
    setup.app.state.semantic_provider = provider(fake)
    event.listen(setup.engine, "checkout", checkout)
    event.listen(setup.engine, "checkin", checkin)
    try:
        response = post(setup, json={"text": "paid 18 yesterday"})
    finally:
        event.remove(setup.engine, "checkout", checkout)
        event.remove(setup.engine, "checkin", checkin)
    assert response.status_code == 201, response.text
    tx = response.json()["candidate"]["transaction"]
    assert tx["occurred_on"] == "2026-10-20" and tx["currency"] == "CAD"


def test_unrepresentable_provider_output_is_private_502(
    upload_setup: UploadSetup, caplog: pytest.LogCaptureFixture
) -> None:
    setup = upload_setup
    setup.app.state.semantic_provider = provider(
        FakeClient(wire(payment_method_hint="PRIVATE\x00"))
    )
    response = post(setup)
    assert response.status_code == 502
    assert "PRIVATE" not in response.text + caplog.text
    assert counts(setup) == (0, 0)
