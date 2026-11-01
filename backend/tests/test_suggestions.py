"""Real HTTP tenancy, exact scoring and dismissal side-effect regression proofs."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_reimbursements_http_postgres import (
    group,
    member,
    status,
)
from test_reimbursements_http_postgres import (
    request as claim_request,
)
from test_transaction_relations_http_postgres import link, transaction_request, tx

from app.models import (
    AuditEvent,
    LedgerMembership,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    SuggestionDismissal,
    TransactionAllocation,
    TransactionRelation,
)
from app.suggestions.scoring import group_reasons, similar_name
from app.suggestions.service import list_suggestions

__all__ = ["upload_setup"]


@pytest.fixture
def suggestions(upload_setup: UploadSetup) -> Iterator[UploadSetup]:
    try:
        yield upload_setup
    finally:
        with upload_setup.engine.begin() as connection:
            for model in (
                SuggestionDismissal,
                ReimbursementExpense,
                ReimbursementPayment,
                ReimbursementGroup,
                TransactionRelation,
            ):
                connection.execute(
                    delete(model).where(
                        model.ledger_id.in_(
                            (
                                upload_setup.access.ledger_id,
                                upload_setup.other.ledger_id,
                            )
                        )
                    )
                )


def request(
    setup: UploadSetup,
    key: str,
    *,
    dismiss: dict[str, str] | None = None,
    **kwargs: Any,
) -> Any:
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", setup.access.ledger_id)
    return setup.client.request(
        "POST" if dismiss is not None else "GET",
        f"/api/v1/ledgers/{ledger}/transactions/{key}/suggestions"
        + ("/dismiss" if dismiss is not None else ""),
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **({"json": dismiss} if dismiss is not None else {}),
        **kwargs,
    )


def inflow(setup: UploadSetup, amount: str = "15", **kwargs: Any) -> str:
    return tx(setup, amount, "inflow", **kwargs)


def outflow(setup: UploadSetup, amount: str = "15", **kwargs: Any) -> str:
    return tx(
        setup, amount, occurred_on=kwargs.pop("occurred_on", "2026-10-20"), **kwargs
    )


def ids(response: Any, kind: str = "refund") -> list[str]:
    assert response.status_code == 200, response.text
    return [row["candidate_id"] for row in response.json()[kind]]


def test_amount_only_excluded_merchant_and_amount_included(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming = inflow(setup)
    other = outflow(setup, merchant_display_name="Completely unrelated vendor")
    matched = outflow(setup)
    with Session(setup.engine) as session:
        direct = list_suggestions(
            access=setup.access, session=session, transaction_id=UUID(incoming)
        )
        assert isinstance(direct.refund[0].score, Decimal)
    result = request(setup, incoming)
    assert ids(result) == [matched]
    assert other not in ids(result)
    assert result.json()["refund"][0]["score"] == "0.65"
    assert result.json()["refund"][0]["reasons"] == [
        "same_merchant",
        "exact_amount",
        "recent_purchase",
    ]


@pytest.mark.parametrize(
    "day,valid",
    [
        ("2026-07-04", True),
        ("2026-07-03", False),
        ("2026-11-01", False),
        ("2026-11-02", False),
    ],
)
def test_window_boundaries(suggestions: UploadSetup, day: str, valid: bool) -> None:
    incoming, expense = inflow(suggestions), outflow(suggestions, occurred_on=day)
    assert ids(request(suggestions, incoming)) == ([expense] if valid else [])


def test_remaining_partial_linked_void_currency_and_transfer(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming = inflow(setup, "5.0001")
    expense = outflow(setup, "15.0002")
    previous = inflow(setup, "10.0001")
    assert link(setup, previous, expense, "10.0001").status_code == 201
    assert ids(request(setup, incoming)) == [expense]
    too_large = inflow(setup, "5.0002")
    assert ids(request(setup, too_large)) == []
    assert link(setup, incoming, expense, "5.0001").status_code == 201
    assert ids(request(setup, incoming)) == []
    voided = outflow(setup, "5.0001")
    assert transaction_request(setup, "POST", voided + "/void").status_code == 200
    outflow(setup, "5.0001", currency="EUR")
    outflow(setup, "5.0001", transaction_kind="transfer")
    assert ids(request(setup, too_large)) == []
    assert ids(request(setup, expense)) == []
    assert ids(request(setup, inflow(setup, "0"))) == []
    assert ids(request(setup, inflow(setup, transaction_kind="transfer"))) == []


def test_voided_refunds_restore_remaining(suggestions: UploadSetup) -> None:
    setup = suggestions
    expense, previous = outflow(setup), inflow(setup)
    assert link(setup, previous, expense, "15").status_code == 201
    incoming = inflow(setup)
    assert ids(request(setup, incoming)) == []
    assert transaction_request(setup, "POST", previous + "/void").status_code == 200
    assert ids(request(setup, incoming)) == [expense]


def test_groups_exact_difference_first_open_claim_and_existing_membership(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming = inflow(setup, "15.0001", source_name="Acme employer")
    partial = group(setup, name="Acme employer travel")
    exact = group(setup, name="Chicago trip")
    assert status(setup, partial, "submitted", submitted_amount="20").status_code == 200
    assert (
        status(setup, exact, "submitted", submitted_amount="15.0001").status_code == 200
    )
    assert ids(request(setup, incoming), "reimbursement_groups")[:2] == [exact, partial]
    open_claim = group(setup)
    expense = outflow(setup, "15.0001")
    assert member(setup, open_claim, expense).status_code == 200
    assert open_claim in ids(request(setup, incoming), "reimbursement_groups")
    assert (
        member(
            setup, exact, incoming, "payments", json={"applied_amount": "0.0001"}
        ).status_code
        == 200
    )
    assert exact not in ids(request(setup, incoming), "reimbursement_groups")
    with setup.engine.connect() as connection:
        submitted_at = connection.scalar(
            select(ReimbursementGroup.submitted_at).where(
                ReimbursementGroup.id == UUID(exact)
            )
        )
        assert submitted_at is not None


def test_forgotten_expenses_need_history_signal_and_exact_sum(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming = inflow(setup, "15.0001", merchant_display_name=None)
    a = outflow(setup, "10.0000")
    b = outflow(setup, "5.0001")
    assert ids(request(setup, incoming), "forgotten_expenses") == []
    historical = outflow(setup, "30")
    claim = group(setup)
    assert member(setup, claim, historical).status_code == 200
    assert set(ids(request(setup, incoming), "forgotten_expenses")) == {a, b}
    assert ids(request(setup, inflow(setup, "15.0002")), "forgotten_expenses") == []
    assert (
        request(
            setup, incoming, dismiss={"kind": "forgotten_expense", "candidate_id": a}
        ).status_code
        == 204
    )
    assert ids(request(setup, incoming), "forgotten_expenses") == []


def test_category_signal_can_qualify_without_merchant(suggestions: UploadSetup) -> None:
    setup = suggestions
    incoming, expense = inflow(setup), outflow(setup, merchant_display_name=None)
    historical = outflow(setup, "30", merchant_display_name="Other")
    claim = group(setup)
    assert member(setup, claim, historical).status_code == 200
    with setup.engine.begin() as connection:
        category = connection.scalar(
            select(TransactionAllocation.category_id).where(
                TransactionAllocation.transaction_id == UUID(historical)
            )
        )
        connection.execute(
            update(TransactionAllocation)
            .where(TransactionAllocation.transaction_id == UUID(expense))
            .values(category_id=category)
        )
    result = request(setup, incoming)
    assert ids(result, "forgotten_expenses") == [expense]
    assert result.json()["forgotten_expenses"][0]["reasons"] == [
        "usual_reimbursable_category",
        "expenses_total",
    ]


def test_dismiss_hides_idempotently_and_preserves_full_details(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming, expense = inflow(setup), outflow(setup)
    before = [
        transaction_request(setup, "GET", key).content for key in (incoming, expense)
    ]
    for _ in range(2):
        assert (
            request(
                setup, incoming, dismiss={"kind": "refund", "candidate_id": expense}
            ).status_code
            == 204
        )
    assert ids(request(setup, incoming)) == []
    assert [
        transaction_request(setup, "GET", key).content for key in (incoming, expense)
    ] == before
    with setup.engine.connect() as connection:
        assert (
            connection.scalar(
                select(func.count())
                .select_from(SuggestionDismissal)
                .where(SuggestionDismissal.ledger_id == setup.access.ledger_id)
            )
            == 1
        )
        assert (
            connection.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.ledger_id == setup.access.ledger_id,
                    AuditEvent.event_type == "transaction.suggestion_dismissed",
                )
            )
            == 1
        )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_member_roles(suggestions: UploadSetup, role: str) -> None:
    setup = suggestions
    incoming, expense = inflow(setup), outflow(setup)
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == setup.access.user_id,
            )
            .values(role=role)
        )
    assert ids(request(setup, incoming)) == [expense]
    assert request(
        setup, incoming, dismiss={"kind": "refund", "candidate_id": expense}
    ).status_code == (403 if role == "viewer" else 204)


def test_tenancy_for_source_candidate_and_ledger(suggestions: UploadSetup) -> None:
    setup = suggestions
    incoming, expense = inflow(setup), outflow(setup)
    foreign = outflow(setup, actor=setup.other)
    for kwargs in ({"actor": setup.other}, {"ledger": setup.other.ledger_id}):
        assert request(setup, incoming, **kwargs).status_code == 404
        assert (
            request(
                setup,
                incoming,
                dismiss={"kind": "refund", "candidate_id": expense},
                **kwargs,
            ).status_code
            == 404
        )
    assert request(setup, foreign).status_code == 404
    assert (
        request(
            setup, foreign, dismiss={"kind": "refund", "candidate_id": expense}
        ).status_code
        == 404
    )
    assert (
        request(
            setup, incoming, dismiss={"kind": "refund", "candidate_id": foreign}
        ).status_code
        == 404
    )
    other_group = group(setup, actor=setup.other, ledger=setup.other.ledger_id)
    assert (
        request(
            setup,
            incoming,
            dismiss={"kind": "reimbursement_group", "candidate_id": other_group},
        ).status_code
        == 404
    )
    assert ids(request(setup, incoming)) == [expense]
    with setup.engine.connect() as connection:
        assert (
            connection.scalar(
                select(func.count())
                .select_from(SuggestionDismissal)
                .where(SuggestionDismissal.ledger_id == setup.access.ledger_id)
            )
            == 0
        )


def test_group_dismissal_does_not_block_empty_claim_deletion(
    suggestions: UploadSetup,
) -> None:
    setup = suggestions
    incoming, claim = inflow(setup), group(setup)
    assert (
        request(
            setup,
            incoming,
            dismiss={"kind": "reimbursement_group", "candidate_id": claim},
        ).status_code
        == 204
    )
    assert claim_request(setup, "DELETE", f"/{claim}").status_code == 204


def test_audit_failure_rolls_back_dismissal(suggestions: UploadSetup) -> None:
    setup = suggestions
    incoming, expense = inflow(setup), outflow(setup)

    def fail(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if statement.startswith("INSERT INTO audit_events"):
            raise RuntimeError("synthetic audit failure")

    event.listen(setup.app.state.provisioning_engine, "before_cursor_execute", fail)
    try:
        assert (
            request(
                setup, incoming, dismiss={"kind": "refund", "candidate_id": expense}
            ).status_code
            == 500
        )
    finally:
        event.remove(setup.app.state.provisioning_engine, "before_cursor_execute", fail)
    assert ids(request(setup, incoming)) == [expense]


def test_pure_name_and_submission_signals() -> None:
    assert similar_name("  ＳＨＯＰ  ", "shop")
    assert not similar_name(None, None)
    reasons = group_reasons(
        amount=Decimal("15.0001"),
        remaining=Decimal("15.0001"),
        source="Acme",
        name="Acme Chicago",
        description=None,
        occurred_on=date(2026, 11, 1),
        submitted_on=date(2026, 10, 31),
        status="submitted",
    )
    assert reasons == ["exact_difference", "similar_payer", "after_submission"]


def test_payment_and_item_signals(suggestions: UploadSetup) -> None:
    from sqlalchemy import insert

    from app.models import PaymentMethod, TransactionItem

    setup = suggestions
    with setup.engine.begin() as connection:
        payment = connection.scalar(
            insert(PaymentMethod)
            .values(ledger_id=setup.access.ledger_id, type="cash")
            .returning(PaymentMethod.id)
        )
    incoming = inflow(
        setup, "5.0001", merchant_display_name=None, payment_method_id=str(payment)
    )
    expense = outflow(
        setup, "10", merchant_display_name="Different", payment_method_id=str(payment)
    )
    with setup.engine.begin() as connection:
        connection.execute(
            insert(TransactionItem).values(
                ledger_id=setup.access.ledger_id,
                transaction_id=UUID(expense),
                item_order=0,
                raw_description="Synthetic item",
                total_amount=Decimal("5.0001"),
            )
        )
    result = request(setup, incoming)
    assert ids(result) == [expense]
    assert result.json()["refund"][0]["reasons"] == [
        "same_payment_method",
        "exact_item_total",
        "recent_purchase",
    ]
    unrelated = inflow(setup, "5.0001", merchant_display_name=None)
    assert ids(request(setup, unrelated)) == []


def test_group_dismissal_hides_and_preserves_income(suggestions: UploadSetup) -> None:
    setup = suggestions
    incoming, key = inflow(setup), group(setup)
    assert status(setup, key, "submitted", submitted_amount="15").status_code == 200
    assert ids(request(setup, incoming), "reimbursement_groups") == [key]
    before = transaction_request(setup, "GET", incoming).content
    assert (
        request(
            setup,
            incoming,
            dismiss={"kind": "reimbursement_group", "candidate_id": key},
        ).status_code
        == 204
    )
    assert ids(request(setup, incoming), "reimbursement_groups") == []
    assert transaction_request(setup, "GET", incoming).content == before


def test_queries_scoped_and_count_independent_of_pool(suggestions: UploadSetup) -> None:
    setup = suggestions
    incoming = inflow(setup)
    outflow(setup)
    statements: list[str] = []

    def observe(_connection: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if sql.startswith("SELECT"):
            statements.append(sql)

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        assert len(ids(request(setup, incoming))) == 1
        count = len(statements)
        for _ in range(8):
            outflow(setup)
        statements.clear()
        assert len(ids(request(setup, incoming))) == 3
        assert len(statements) == count
        for sql in statements:
            if (
                "transactions" in sql
                or "suggestion_dismissals" in sql
                or "reimbursement_" in sql
            ):
                assert "ledger_id =" in sql
        pools = [
            sql
            for sql in statements
            if "FROM transactions" in sql and "transactions.occurred_on <" in sql
        ]
        assert len(pools) == 1 and "LIMIT" in pools[0]
        group_pools = [
            sql
            for sql in statements
            if sql.startswith("SELECT reimbursement_groups.id") and "sum(" not in sql
        ]
        assert len(group_pools) == 1 and "LIMIT" in group_pools[0]
        balances = [sql for sql in statements if "remaining" in sql and "sum(" in sql]
        assert len(balances) == 1 and "reimbursement_groups.id IN" in balances[0]
    finally:
        event.remove(engine, "before_cursor_execute", observe)


def test_minimum_business_date_and_reverse_link(suggestions: UploadSetup) -> None:
    setup = suggestions
    assert ids(request(setup, inflow(setup, occurred_on="0001-01-01"))) == []
    incoming, expense = inflow(setup), outflow(setup)
    assert link(setup, expense, incoming, None, "related_to").status_code == 201
    assert ids(request(setup, incoming)) == []
