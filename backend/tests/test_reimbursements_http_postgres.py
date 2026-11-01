"""Offline reimbursement API money, lifecycle, tenancy and atomicity proofs."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, insert, select, update
from test_evidence_upload_http_postgres import UploadSetup, code, upload_setup
from test_transaction_relations_http_postgres import transaction_request, tx

from app.models import (
    AuditEvent,
    CorrectionEvent,
    LedgerMembership,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    Transaction,
    TransactionAllocation,
)

__all__ = ["upload_setup"]


@pytest.fixture
def reimbursements(upload_setup: UploadSetup) -> Iterator[UploadSetup]:
    try:
        yield upload_setup
    finally:
        with upload_setup.engine.begin() as conn:
            for model in (
                ReimbursementExpense,
                ReimbursementPayment,
                ReimbursementGroup,
            ):
                conn.execute(
                    delete(model).where(
                        model.ledger_id.in_(
                            (
                                upload_setup.access.ledger_id,
                                upload_setup.other.ledger_id,
                            )
                        )
                    )
                )


def request(setup: UploadSetup, method: str, suffix: str = "", **kwargs: Any) -> Any:
    actor = kwargs.pop("actor", setup.access)
    ledger = kwargs.pop("ledger", setup.access.ledger_id)
    return setup.client.request(
        method,
        f"/api/v1/ledgers/{ledger}/reimbursements{suffix}",
        headers={
            "Authorization": "Bearer " + setup.token_for(subject=str(actor.user_id))
        },
        **kwargs,
    )


def group(setup: UploadSetup, **changes: Any) -> str:
    actor = changes.pop("actor", setup.access)
    ledger = changes.pop("ledger", setup.access.ledger_id)
    response = request(
        setup,
        "POST",
        actor=actor,
        ledger=ledger,
        json={"name": "Synthetic claim", "currency": "USD"} | changes,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def member(
    setup: UploadSetup,
    key: str,
    transaction: str,
    kind: str = "expenses",
    method: str = "PUT",
    **kwargs: Any,
) -> Any:
    if method == "PUT" and "json" not in kwargs:
        kwargs["json"] = {}
    return request(setup, method, f"/{key}/{kind}/{transaction}", **kwargs)


def status(setup: UploadSetup, key: str, value: str, **changes: Any) -> Any:
    return request(setup, "POST", f"/{key}/status", json={"status": value} | changes)


@pytest.mark.parametrize(
    "submitted,approved,paid,cancelled,expected_status,difference",
    [
        (False, None, None, False, "open", None),
        (True, None, None, False, "submitted", "100.1234"),
        (True, None, "50.0001", False, "partially_reimbursed", "50.1233"),
        (True, "80.0123", "50.0001", False, "partially_reimbursed", "30.0122"),
        (True, "0.0000", "50.0001", False, "reimbursed", "-50.0001"),
        (True, "80.0123", "50.0001", True, "cancelled", "30.0122"),
        (False, None, None, True, "cancelled", None),
    ],
)
def test_list_difference_matches_detail(
    reimbursements: UploadSetup,
    submitted: bool,
    approved: str | None,
    paid: str | None,
    cancelled: bool,
    expected_status: str,
    difference: str | None,
) -> None:
    setup = reimbursements
    key = group(setup)
    if submitted:
        assert (
            status(
                setup,
                key,
                "submitted",
                submitted_amount="100.1234",
                approved_amount=approved,
            ).status_code
            == 200
        )
    if paid is not None:
        assert (
            member(
                setup,
                key,
                tx(setup, paid, "inflow"),
                "payments",
                json={"applied_amount": paid},
            ).status_code
            == 200
        )
    if cancelled:
        assert status(setup, key, "cancelled").status_code == 200
    detail = request(setup, "GET", f"/{key}").json()
    listing = request(setup, "GET", f"?status={expected_status}").json()
    assert len(listing["items"]) == 1
    summary = listing["items"][0]
    assert summary["id"] == key
    assert summary["status"] == detail["status"] == expected_status
    assert summary["difference"] == detail["difference"] == difference


def test_partial_expenses_default_submission_and_claim_states(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key = group(setup)
    initial = request(setup, "GET", f"/{key}").json()
    assert initial["status"] == "open"
    assert initial["expense_total"] == initial["reimbursed_amount"] == "0.0000"
    assert initial["submitted_amount"] is initial["approved_amount"] is None
    assert initial["difference"] is None
    a, b, personal, rejected = (tx(setup, amount) for amount in ("15", "10", "3", "4"))
    saved = member(setup, key, a)
    assert saved.status_code == 200, saved.text
    assert saved.json()["expenses"][0]["reimbursable_amount"] == "15.0000"
    assert saved.json()["expenses"][0]["claim_status"] == "planned"
    for transaction, body in (
        (b, {"reimbursable_amount": "4.25", "claim_status": "partially_approved"}),
        (personal, {"claim_status": "personal"}),
        (rejected, {"claim_status": "rejected"}),
    ):
        assert member(setup, key, transaction, json=body).status_code == 200
    submitted = status(setup, key, "submitted")
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["expense_total"] == "26.2500"
    assert body["submitted_amount"] == body["difference"] == "19.2500"
    assert body["status"] == "submitted"
    assert len(body["expenses"]) == 4
    assert all(row["active"] for row in body["expenses"])
    for row in body["expenses"]:
        counterpart = row["counterpart"]
        assert counterpart["id"] == row["transaction_id"]
        assert counterpart["direction"] == "outflow"
        assert counterpart["currency"] == "USD"
        assert counterpart["transaction_kind"] == "adjustment"
        assert counterpart["status"] == "confirmed"
        assert counterpart["merchant_display_name"] == "Synthetic"
        assert counterpart["occurred_on"] == "2026-11-01"
    # Submission is a snapshot; subsequent expense edits cannot rewrite it.
    assert member(setup, key, b, json={"reimbursable_amount": "2"}).status_code == 200
    assert request(setup, "GET", f"/{key}").json()["submitted_amount"] == "19.2500"


def test_multiple_payments_recompute_update_detach_void_and_warning(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key = group(setup)
    expense = tx(setup, "15")
    first = tx(setup, "10", "inflow", transaction_kind="reimbursement")
    second = tx(setup, "10", "inflow")
    assert member(setup, key, expense).status_code == 200
    assert status(setup, key, "submitted").status_code == 200
    saved = member(setup, key, first, "payments", json={"applied_amount": "5"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "partially_reimbursed"
    assert saved.json()["reimbursed_amount"] == "5.0000"
    assert saved.json()["difference"] == "10.0000"
    assert saved.json()["payments"][0]["kind_warning"] is False
    saved = member(setup, key, second, "payments", json={"applied_amount": "10"})
    assert saved.status_code == 200
    assert saved.json()["status"] == "reimbursed"
    assert saved.json()["reimbursed_amount"] == "15.0000"
    assert saved.json()["difference"] == "0.0000"
    assert (
        next(
            row for row in saved.json()["payments"] if row["transaction_id"] == second
        )["kind_warning"]
        is True
    )
    updated = member(setup, key, second, "payments", json={"applied_amount": "2"})
    assert updated.json()["reimbursed_amount"] == "7.0000"
    assert updated.json()["status"] == "partially_reimbursed"
    assert transaction_request(setup, "POST", first + "/void").status_code == 200
    body = request(setup, "GET", f"/{key}").json()
    assert body["reimbursed_amount"] == "2.0000" and len(body["payments"]) == 2
    assert sum(row["active"] for row in body["payments"]) == 1
    detached = member(setup, key, second, "payments", "DELETE")
    assert detached.status_code == 200
    assert detached.json()["reimbursed_amount"] == "0.0000"
    assert detached.json()["status"] == "submitted"
    code(
        member(setup, key, first, "payments", json={"applied_amount": "1"}),
        409,
        "transaction_voided",
    )
    code(member(setup, key, second, "payments", "DELETE"), 404, "not_found")


@pytest.mark.parametrize("kind", ["expenses", "payments"])
def test_cross_group_limits_cancel_release_and_void_retention(
    reimbursements: UploadSetup, kind: str
) -> None:
    setup = reimbursements
    transaction = tx(setup, "10", "outflow" if kind == "expenses" else "inflow")
    first, second = group(setup), group(setup)
    amount = "reimbursable_amount" if kind == "expenses" else "applied_amount"
    assert (
        member(setup, first, transaction, kind, json={amount: "7"}).status_code == 200
    )
    assert (
        member(setup, second, transaction, kind, json={amount: "3"}).status_code == 200
    )
    code(
        member(setup, second, transaction, kind, json={amount: "3.0001"}),
        422,
        "reimbursement_limit_exceeded",
    )
    assert status(setup, first, "cancelled").status_code == 200
    assert (
        member(setup, second, transaction, kind, json={amount: "10"}).status_code == 200
    )
    code(
        member(setup, first, transaction, kind, json={amount: "0.0001"}),
        409,
        "reimbursement_conflict",
    )
    code(request(setup, "DELETE", f"/{first}"), 409, "reimbursement_conflict")
    assert transaction_request(setup, "POST", transaction + "/void").status_code == 200
    for key in (first, second):
        detail = request(setup, "GET", f"/{key}").json()
        assert len(detail[kind]) == 1 and detail[kind][0]["active"] is False
        assert detail["expense_total"] == detail["reimbursed_amount"] == "0.0000"
        assert member(setup, key, transaction, kind, "DELETE").status_code == 200
        assert request(setup, "DELETE", f"/{key}").status_code == 204


@pytest.mark.parametrize("claim_status", ["personal", "rejected"])
def test_excluded_submission_claims_still_consume_transaction_cap(
    reimbursements: UploadSetup, claim_status: str
) -> None:
    setup = reimbursements
    transaction, first, second = tx(setup, "5"), group(setup), group(setup)
    assert (
        member(
            setup, first, transaction, json={"claim_status": claim_status}
        ).status_code
        == 200
    )
    code(member(setup, second, transaction), 422, "reimbursement_limit_exceeded")
    submitted = status(setup, first, "submitted").json()
    assert submitted["submitted_amount"] == "0.0000"
    assert submitted["status"] == "reimbursed"


@pytest.mark.parametrize(
    "kind,direction,currency,amount",
    [
        ("expenses", "inflow", "USD", "1"),
        ("payments", "outflow", "USD", "1"),
        ("expenses", "outflow", "EUR", "1"),
        ("payments", "inflow", "EUR", "1"),
        ("expenses", "outflow", "USD", "10.0001"),
        ("payments", "inflow", "USD", "10.0001"),
    ],
)
def test_membership_direction_currency_and_amount_bounds(
    reimbursements: UploadSetup, kind: str, direction: str, currency: str, amount: str
) -> None:
    setup = reimbursements
    field = "reimbursable_amount" if kind == "expenses" else "applied_amount"
    response = member(
        setup,
        group(setup),
        tx(setup, "10", direction, currency=currency),
        kind,
        json={field: amount},
    )
    code(response, 422, "invalid_reimbursement")


@pytest.mark.parametrize("kind", ["expenses", "payments"])
@pytest.mark.parametrize("amount", ["-1", "0.00001", "NaN", 0.1, True])
def test_strict_member_money(
    reimbursements: UploadSetup, kind: str, amount: Any
) -> None:
    setup = reimbursements
    field = "reimbursable_amount" if kind == "expenses" else "applied_amount"
    transaction = tx(setup, "1", "outflow" if kind == "expenses" else "inflow")
    code(
        member(setup, group(setup), transaction, kind, json={field: amount}),
        422,
        "validation_error",
    )


def test_precision_zero_expense_zero_payment_and_server_owned_totals(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key = group(setup, reimbursed_amount="999")
    expense, payment = tx(setup, "0.0001"), tx(setup, "0.0001", "inflow")
    assert (
        member(setup, key, expense, json={"reimbursable_amount": "0"}).status_code
        == 200
    )
    assert member(setup, key, expense).status_code == 200
    code(
        member(setup, key, payment, "payments", json={"applied_amount": "0"}),
        422,
        "validation_error",
    )
    assert status(setup, key, "submitted", reimbursed_amount="999").status_code == 200
    paid = member(setup, key, payment, "payments", json={"applied_amount": "0.0001"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["expense_total"] == paid.json()["reimbursed_amount"] == "0.0001"
    assert paid.json()["difference"] == "0.0000"
    patched = request(setup, "PATCH", f"/{key}", json={"reimbursed_amount": "999"})
    assert patched.status_code == 200
    assert patched.json()["reimbursed_amount"] == "0.0001"


def test_target_override_overpayment_open_and_terminal_totals(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key = group(setup)
    payment = tx(setup, "15", "inflow")
    saved = member(setup, key, payment, "payments", json={"applied_amount": "10"})
    assert saved.status_code == 200
    assert saved.json()["status"] == "open" and saved.json()["difference"] is None
    submitted = status(
        setup, key, "submitted", submitted_amount="20", approved_amount="12"
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "partially_reimbursed"
    assert submitted.json()["difference"] == "2.0000"
    paid = member(setup, key, payment, "payments", json={"applied_amount": "15"})
    assert paid.json()["status"] == "reimbursed"
    assert paid.json()["difference"] == "-3.0000"
    revised = status(setup, key, "submitted", approved_amount="25").json()
    assert revised["submitted_amount"] == "20.0000"
    assert revised["status"] == "partially_reimbursed"
    cleared = status(setup, key, "submitted", approved_amount=None).json()
    assert cleared["approved_amount"] is None and cleared["difference"] == "5.0000"
    assert status(setup, key, "submitted", approved_amount="25").status_code == 200
    closed = status(setup, key, "closed").json()
    assert closed["status"] == "closed" and closed["difference"] == "10.0000"
    assert closed["closed_at"] is not None
    assert (
        member(setup, key, payment, "payments", "DELETE").json()["status"] == "closed"
    )
    assert request(setup, "GET", f"/{key}").json()["reimbursed_amount"] == "0.0000"
    terminal = member(
        setup, key, payment, "payments", json={"applied_amount": "1"}
    ).json()
    assert terminal["status"] == "closed" and terminal["reimbursed_amount"] == "1.0000"


@pytest.mark.parametrize(
    "current",
    ["open", "submitted", "partially_reimbursed", "reimbursed", "closed", "cancelled"],
)
def test_lifecycle_transition_table(reimbursements: UploadSetup, current: str) -> None:
    setup = reimbursements
    targets = (
        "open",
        "submitted",
        "partially_reimbursed",
        "reimbursed",
        "closed",
        "cancelled",
    )
    for target in targets:
        key = group(setup)
        if current in {"submitted", "partially_reimbursed", "reimbursed"}:
            assert (
                status(setup, key, "submitted", submitted_amount="10").status_code
                == 200
            )
        if current in {"partially_reimbursed", "reimbursed"}:
            payment = tx(setup, "10", "inflow")
            assert (
                member(
                    setup,
                    key,
                    payment,
                    "payments",
                    json={
                        "applied_amount": "5"
                        if current == "partially_reimbursed"
                        else "10"
                    },
                ).status_code
                == 200
            )
        if current in {"closed", "cancelled"}:
            assert status(setup, key, current).status_code == 200
        assert request(setup, "GET", f"/{key}").json()["status"] == current
        allowed = (
            target == current and current in {"open", "closed", "cancelled"}
        ) or (
            current not in {"closed", "cancelled"}
            and target in {"submitted", "closed", "cancelled"}
        )
        response = status(setup, key, target)
        if allowed:
            assert response.status_code == 200, response.text
        else:
            code(response, 409, "reimbursement_conflict")


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_every_endpoint_allows_ledger_writers(
    reimbursements: UploadSetup, role: str
) -> None:
    setup = reimbursements
    actor = setup.access if role == "owner" else setup.other
    if role == "editor":
        with setup.engine.begin() as conn:
            conn.execute(
                insert(LedgerMembership).values(
                    ledger_id=setup.access.ledger_id,
                    user_id=actor.user_id,
                    role=role,
                )
            )
    expense, payment = tx(setup), tx(setup, "5", "inflow")
    key = group(setup, actor=actor)
    for method, suffix, body, expected in (
        ("GET", "", None, 200),
        ("GET", f"/{key}", None, 200),
        ("PATCH", f"/{key}", {"name": "Updated claim"}, 200),
        ("PUT", f"/{key}/expenses/{expense}", {}, 200),
        ("PUT", f"/{key}/payments/{payment}", {"applied_amount": "5"}, 200),
        ("POST", f"/{key}/status", {"status": "submitted"}, 200),
        ("DELETE", f"/{key}/expenses/{expense}", None, 200),
        ("DELETE", f"/{key}/payments/{payment}", None, 200),
        ("DELETE", f"/{key}", None, 204),
    ):
        response = request(
            setup,
            method,
            suffix,
            actor=actor,
            **({"json": body} if body is not None else {}),
        )
        assert response.status_code == expected, response.text
    with setup.engine.connect() as conn:
        rows = (
            conn.execute(
                select(AuditEvent).where(
                    AuditEvent.resource_id == UUID(key),
                )
            )
            .mappings()
            .all()
        )
    assert len(rows) == 8
    assert all(
        row["user_id"] == actor.user_id and row["metadata_json"] is None for row in rows
    )


def test_every_endpoint_tenancy_viewer_and_same_token_revocation(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key, expense, payment = group(setup), tx(setup), tx(setup, "5", "inflow")
    assert member(setup, key, expense).status_code == 200
    assert (
        member(
            setup, key, payment, "payments", json={"applied_amount": "5"}
        ).status_code
        == 200
    )
    routes: tuple[tuple[str, str, dict[str, str] | None], ...] = (
        ("POST", "", {"name": "private", "currency": "USD"}),
        ("GET", "", None),
        ("GET", f"/{key}", None),
        ("PATCH", f"/{key}", {"name": "private"}),
        ("DELETE", f"/{key}", None),
        ("POST", f"/{key}/status", {"status": "submitted"}),
        ("PUT", f"/{key}/expenses/{expense}", {}),
        ("DELETE", f"/{key}/expenses/{expense}", None),
        ("PUT", f"/{key}/payments/{payment}", {"applied_amount": "1"}),
        ("DELETE", f"/{key}/payments/{payment}", None),
    )
    for method, suffix, body in routes:
        code(
            request(setup, method, suffix, actor=setup.other, json=body),
            404,
            "not_found",
        )
    with setup.engine.begin() as conn:
        conn.execute(
            insert(LedgerMembership).values(
                ledger_id=setup.access.ledger_id,
                user_id=setup.other.user_id,
                role="viewer",
            )
        )
    before = request(setup, "GET", f"/{key}").json()
    for method, suffix, body in routes:
        response = request(setup, method, suffix, actor=setup.other, json=body)
        if method == "GET":
            assert response.status_code == 200
        else:
            code(response, 403, "insufficient_ledger_role")
    assert request(setup, "GET", f"/{key}").json() == before
    with setup.engine.begin() as conn:
        conn.execute(
            delete(LedgerMembership).where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
                LedgerMembership.user_id == setup.other.user_id,
            )
        )
    for method, suffix, body in routes:
        code(
            request(setup, method, suffix, actor=setup.other, json=body),
            404,
            "not_found",
        )


def test_foreign_group_and_member_ids_are_indistinguishable_from_missing(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    own = group(setup)
    foreign = group(setup, actor=setup.other, ledger=setup.other.ledger_id)
    expense, payment = (
        tx(setup, actor=setup.other),
        tx(setup, "5", "inflow", actor=setup.other),
    )
    for method, suffix, body in (
        ("GET", "", None),
        ("PATCH", "", {"name": "changed"}),
        ("DELETE", "", None),
        ("POST", "/status", {"status": "submitted"}),
        ("PUT", f"/expenses/{expense}", {}),
        ("DELETE", f"/expenses/{expense}", None),
        ("PUT", f"/payments/{payment}", {"applied_amount": "1"}),
        ("DELETE", f"/payments/{payment}", None),
    ):
        denied = request(setup, method, f"/{foreign}{suffix}", json=body)
        missing = request(setup, method, f"/{uuid4()}{suffix}", json=body)
        code(denied, 404, "not_found")
        assert denied.json() == missing.json()
    for kind, transaction, body in (
        ("expenses", expense, {}),
        ("payments", payment, {"applied_amount": "1"}),
    ):
        for method in ("PUT", "DELETE"):
            code(
                member(
                    setup,
                    own,
                    transaction,
                    kind,
                    method,
                    **({"json": body} if method == "PUT" else {}),
                ),
                404,
                "not_found",
            )
    items = request(setup, "GET").json()["items"]
    assert [row["id"] for row in items] == [own]
    assert items[0]["difference"] is None


def test_membership_keeps_transaction_contracts_and_blocks_financial_edits(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key, expense, payment = group(setup), tx(setup), tx(setup, "5", "inflow")
    detail = {
        key: transaction_request(setup, "GET", key).json() for key in (expense, payment)
    }
    listing = transaction_request(setup, "GET").json()
    with setup.engine.connect() as conn:
        before = [
            conn.execute(select(model)).all()
            for model in (Transaction, TransactionAllocation, CorrectionEvent)
        ]
    assert member(setup, key, expense).status_code == 200
    assert (
        member(
            setup, key, payment, "payments", json={"applied_amount": "5"}
        ).status_code
        == 200
    )
    assert transaction_request(setup, "GET").json() == listing
    with setup.engine.connect() as conn:
        assert [
            conn.execute(select(model)).all()
            for model in (Transaction, TransactionAllocation, CorrectionEvent)
        ] == before
    for kind, transaction in (("expenses", expense), ("payments", payment)):
        assert (
            transaction_request(setup, "GET", transaction).json() == detail[transaction]
        )
        for changes in (
            {
                "amount": "1",
                "allocations": [
                    {**detail[transaction]["allocations"][0], "amount": "1"}
                ],
            },
            {
                "direction": "inflow" if kind == "expenses" else "outflow",
                "allocations": detail[transaction]["allocations"],
            },
            {"currency": "EUR", "allocations": detail[transaction]["allocations"]},
        ):
            code(
                transaction_request(setup, "PATCH", transaction, json=changes),
                409,
                "transaction_relations_conflict",
            )
        assert (
            transaction_request(
                setup,
                "PATCH",
                transaction,
                json={"notes": "Allowed", "amount": detail[transaction]["amount"]},
            ).status_code
            == 200
        )
        assert member(setup, key, transaction, kind, "DELETE").status_code == 200
        assert (
            transaction_request(
                setup,
                "PATCH",
                transaction,
                json={
                    "currency": "EUR",
                    "allocations": detail[transaction]["allocations"],
                },
            ).status_code
            == 200
        )


def test_void_expense_is_excluded_from_default_submission_and_delete_is_guarded(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key, expense = group(setup), tx(setup)
    assert member(setup, key, expense).status_code == 200
    code(request(setup, "DELETE", f"/{key}"), 409, "reimbursement_conflict")
    assert transaction_request(setup, "POST", expense + "/void").status_code == 200
    body = status(setup, key, "submitted").json()
    assert body["expense_total"] == body["submitted_amount"] == "0.0000"
    assert body["expenses"][0]["active"] is False
    code(member(setup, key, expense), 409, "transaction_voided")
    code(request(setup, "DELETE", f"/{key}"), 409, "reimbursement_conflict")


def test_idempotent_upserts_and_status_have_no_duplicate_audit(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    key, expense, payment = group(setup), tx(setup), tx(setup, "5", "inflow")
    operations = (
        (
            "PUT",
            f"/{key}/expenses/{expense}",
            {"reimbursable_amount": "5", "claim_status": "planned"},
        ),
        ("PUT", f"/{key}/payments/{payment}", {"applied_amount": "5"}),
        ("POST", f"/{key}/status", {"status": "submitted"}),
        ("PATCH", f"/{key}", {"name": "Same name"}),
    )
    for method, suffix, body in operations:
        first = request(setup, method, suffix, json=body)
        assert first.status_code == 200, first.text
        with setup.engine.connect() as conn:
            before = conn.execute(select(AuditEvent)).all()
        repeated = request(setup, method, suffix, json=body)
        assert repeated.status_code == 200 and repeated.json() == first.json()
        with setup.engine.connect() as conn:
            assert conn.execute(select(AuditEvent)).all() == before


@pytest.mark.parametrize(
    "operation",
    [
        "create",
        "patch",
        "status",
        "expense_put",
        "expense_delete",
        "payment_put",
        "payment_delete",
        "delete",
        "void",
    ],
)
def test_audit_failure_rolls_back_every_write(
    reimbursements: UploadSetup, operation: str
) -> None:
    setup = reimbursements
    key, expense, payment = group(setup), tx(setup), tx(setup, "5", "inflow")
    if operation in {"expense_delete", "void"}:
        assert member(setup, key, expense).status_code == 200
    if operation in {"payment_delete", "void"}:
        assert (
            member(
                setup, key, payment, "payments", json={"applied_amount": "5"}
            ).status_code
            == 200
        )
    tables = (
        ReimbursementGroup,
        ReimbursementExpense,
        ReimbursementPayment,
        Transaction,
        AuditEvent,
        CorrectionEvent,
    )
    with setup.engine.connect() as conn:
        before = [conn.execute(select(model)).all() for model in tables]

    def fail(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if sql.startswith("INSERT INTO audit_events"):
            raise RuntimeError("synthetic-private-audit-failure")

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", fail)
    try:
        routes = {
            "create": ("POST", "", {"name": "new", "currency": "USD"}),
            "patch": ("PATCH", f"/{key}", {"name": "changed"}),
            "status": (
                "POST",
                f"/{key}/status",
                {"status": "submitted", "submitted_amount": "10"},
            ),
            "expense_put": ("PUT", f"/{key}/expenses/{expense}", {}),
            "expense_delete": ("DELETE", f"/{key}/expenses/{expense}", None),
            "payment_put": (
                "PUT",
                f"/{key}/payments/{payment}",
                {"applied_amount": "5"},
            ),
            "payment_delete": ("DELETE", f"/{key}/payments/{payment}", None),
            "delete": ("DELETE", f"/{key}", None),
        }
        if operation == "void":
            response = transaction_request(setup, "POST", payment + "/void")
        else:
            method, suffix, body = routes[operation]
            response = request(setup, method, suffix, json=body)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    code(response, 500, "internal_error")
    assert "synthetic-private" not in response.text
    with setup.engine.connect() as conn:
        assert [conn.execute(select(model)).all() for model in tables] == before


def test_list_and_member_pagination_are_bounded_and_totals_are_complete(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    keys = [group(setup) for _ in range(3)]
    assert status(setup, keys[0], "cancelled").status_code == 200
    cancelled = request(setup, "GET", "?status=cancelled").json()
    assert [row["id"] for row in cancelled["items"]] == keys[:1]
    page = request(setup, "GET", "?limit=2").json()
    rest = request(setup, "GET", "?limit=2&cursor=" + page["next_cursor"]).json()
    assert len(page["items"]) == 2 and len(rest["items"]) == 1
    assert {row["id"] for row in page["items"] + rest["items"]} == set(keys)
    assert rest["next_cursor"] is None
    key = keys[1]
    for _ in range(3):
        assert member(setup, key, tx(setup, "1")).status_code == 200
        assert (
            member(
                setup,
                key,
                tx(setup, "1", "inflow"),
                "payments",
                json={"applied_amount": "1"},
            ).status_code
            == 200
        )
    selects: list[str] = []

    def observe(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if sql.startswith("SELECT"):
            selects.append(sql)

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        single_group = request(setup, "GET", "?limit=1").json()
        list_count = len(selects)
        selects.clear()
        all_groups = request(setup, "GET", "?limit=100").json()
        assert len(single_group["items"]) == 1 and len(all_groups["items"]) == 3
        assert len(selects) == list_count
        assert sum("FROM reimbursement_groups" in sql for sql in selects) == 1
        selects.clear()
        one = request(setup, "GET", f"/{key}?member_limit=1").json()
        one_count = len(selects)
        selects.clear()
        all_members = request(setup, "GET", f"/{key}?member_limit=100").json()
        assert len(selects) == one_count
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert one["expense_total"] == one["reimbursed_amount"] == "3.0000"
    for kind in ("expenses", "payments"):
        assert len(one[kind]) == 1 and len(all_members[kind]) == 3
    next_page = request(
        setup,
        "GET",
        f"/{key}?member_limit=2&expense_cursor={one['next_expense_cursor']}&payment_cursor={one['next_payment_cursor']}",
    ).json()
    for kind in ("expenses", "payments"):
        assert len(next_page[kind]) == 2
        assert {row["transaction_id"] for row in one[kind] + next_page[kind]} == {
            row["transaction_id"] for row in all_members[kind]
        }
    assert next_page["next_expense_cursor"] is next_page["next_payment_cursor"] is None


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "limit=1&limit=2",
        "status=invalid",
        "cursor=bad",
        "unknown=x",
    ],
)
def test_list_query_validation(reimbursements: UploadSetup, query: str) -> None:
    code(request(reimbursements, "GET", "?" + query), 422, "validation_error")


@pytest.mark.parametrize(
    "query",
    [
        "member_limit=0",
        "member_limit=101",
        "expense_cursor=bad",
        "payment_cursor=bad",
        "unknown=x",
    ],
)
def test_detail_query_validation(reimbursements: UploadSetup, query: str) -> None:
    code(
        request(reimbursements, "GET", f"/{group(reimbursements)}?{query}"),
        422,
        "validation_error",
    )


def test_authorization_precedes_body_and_uuid_parsing(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    path = f"/api/v1/ledgers/{setup.access.ledger_id}/reimbursements/bad/status"
    code(setup.client.post(path, content="invalid"), 401, "authentication_required")
    code(
        request(setup, "POST", "/bad/status", actor=setup.other, content="invalid"),
        404,
        "not_found",
    )
    with setup.engine.begin() as conn:
        conn.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
            )
            .values(role="viewer")
        )
    code(
        request(setup, "POST", "/bad/status", content="invalid"),
        403,
        "insufficient_ledger_role",
    )


@pytest.mark.parametrize("kind", ["expenses", "payments"])
def test_aggregate_storage_overflow_is_rejected_atomically(
    reimbursements: UploadSetup, kind: str
) -> None:
    setup = reimbursements
    key = group(setup)
    maximum = "999999999999999.9999"
    direction = "outflow" if kind == "expenses" else "inflow"
    amount = "reimbursable_amount" if kind == "expenses" else "applied_amount"
    first, second = tx(setup, maximum, direction), tx(setup, "0.0001", direction)
    assert member(setup, key, first, kind, json={amount: maximum}).status_code == 200
    if kind == "expenses":
        assert (
            member(setup, key, second, kind, json={amount: "0.0001"}).status_code == 200
        )
    before = request(setup, "GET", f"/{key}").json()
    with setup.engine.connect() as conn:
        audits = conn.execute(select(AuditEvent)).all()
    response = (
        status(setup, key, "submitted")
        if kind == "expenses"
        else member(setup, key, second, kind, json={amount: "0.0001"})
    )
    code(response, 422, "invalid_reimbursement")
    assert request(setup, "GET", f"/{key}").json() == before
    with setup.engine.connect() as conn:
        assert conn.execute(select(AuditEvent)).all() == audits


def test_reimbursement_queries_and_writes_are_explicitly_ledger_scoped(
    reimbursements: UploadSetup,
) -> None:
    setup = reimbursements
    expense, payment = tx(setup), tx(setup, "5", "inflow")
    observations: list[tuple[str, bool]] = []

    def observe(_conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        for table in (
            "reimbursement_groups",
            "reimbursement_expenses",
            "reimbursement_payments",
        ):
            if table not in sql:
                continue
            if sql.startswith(("SELECT", "UPDATE", "DELETE")):
                observations.append(
                    (table, f"{table}.ledger_id =" in sql.split("WHERE", 1)[-1])
                )
            elif sql.startswith("INSERT"):
                observations.append((table, "ledger_id" in sql.split("VALUES", 1)[0]))

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        key = group(setup)
        assert member(setup, key, expense).status_code == 200
        assert (
            member(
                setup, key, payment, "payments", json={"applied_amount": "5"}
            ).status_code
            == 200
        )
        assert request(setup, "GET").status_code == 200
        assert request(setup, "GET", f"/{key}").status_code == 200
        assert (
            request(setup, "PATCH", f"/{key}", json={"name": "Changed"}).status_code
            == 200
        )
        assert status(setup, key, "submitted").status_code == 200
        assert transaction_request(setup, "POST", payment + "/void").status_code == 200
        assert member(setup, key, payment, "payments", "DELETE").status_code == 200
        assert member(setup, key, expense, "expenses", "DELETE").status_code == 200
        assert request(setup, "DELETE", f"/{key}").status_code == 204
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert {table for table, _scoped in observations} == {
        "reimbursement_groups",
        "reimbursement_expenses",
        "reimbursement_payments",
    }
    assert all(scoped for _table, scoped in observations), observations


@pytest.mark.parametrize(
    "kind,current,voided,allowed",
    [
        (None, "open", False, True),
        (None, "submitted", False, False),
        (None, "closed", False, False),
        (None, "cancelled", False, False),
        ("expenses", "open", False, False),
        ("payments", "open", False, False),
        ("expenses", "open", True, False),
        ("payments", "open", True, False),
        ("expenses", "cancelled", False, False),
        ("payments", "cancelled", False, False),
    ],
)
def test_group_currency_changes_require_open_group_without_retained_members(
    reimbursements: UploadSetup,
    kind: str | None,
    current: str,
    voided: bool,
    allowed: bool,
) -> None:
    setup = reimbursements
    key = group(setup)
    if kind is not None:
        transaction = tx(setup, "5", "outflow" if kind == "expenses" else "inflow")
        body = {} if kind == "expenses" else {"applied_amount": "5"}
        assert member(setup, key, transaction, kind, json=body).status_code == 200
        if voided:
            assert (
                transaction_request(setup, "POST", transaction + "/void").status_code
                == 200
            )
    if current != "open":
        changes = {"submitted_amount": "10"} if current == "submitted" else {}
        assert status(setup, key, current, **changes).status_code == 200
    before = request(setup, "GET", f"/{key}").json()
    response = request(setup, "PATCH", f"/{key}", json={"currency": "EUR"})
    if allowed:
        assert response.status_code == 200, response.text
        assert response.json()["currency"] == "EUR"
    else:
        code(response, 409, "reimbursement_conflict")
        assert request(setup, "GET", f"/{key}").json() == before


def test_reimbursement_audit_fault_rolls_back_member_void_and_group_recompute(
    reimbursements: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.reimbursements import state

    setup = reimbursements
    key, payment = group(setup), tx(setup, "5", "inflow")
    assert status(setup, key, "submitted", submitted_amount="10").status_code == 200
    assert (
        member(
            setup, key, payment, "payments", json={"applied_amount": "5"}
        ).status_code
        == 200
    )
    before_group = request(setup, "GET", f"/{key}").json()
    before_transaction = transaction_request(setup, "GET", payment).json()
    with setup.engine.connect() as conn:
        before_audit = conn.execute(select(AuditEvent)).all()

    def fail(**_kwargs: Any) -> None:
        raise RuntimeError("synthetic-private-reimbursement-audit-failure")

    monkeypatch.setattr(state, "insert_resource_audits", fail)
    response = transaction_request(setup, "POST", payment + "/void")
    code(response, 500, "internal_error")
    assert "synthetic-private" not in response.text
    assert request(setup, "GET", f"/{key}").json() == before_group
    assert transaction_request(setup, "GET", payment).json() == before_transaction
    with setup.engine.connect() as conn:
        assert conn.execute(select(AuditEvent)).all() == before_audit


@pytest.mark.parametrize("payment_kind", ["adjustment", "reimbursement"])
def test_payment_put_warning_describes_target_outside_first_member_page(
    reimbursements: UploadSetup, payment_kind: str
) -> None:
    setup = reimbursements
    key = group(setup)
    transaction = tx(setup, "1", "inflow", transaction_kind=payment_kind)
    transaction_id = UUID(transaction)
    earlier_ids = [UUID(int=transaction_id.int - index - 1) for index in range(50)]
    other_kind = "reimbursement" if payment_kind == "adjustment" else "adjustment"
    with setup.engine.begin() as conn:
        original = dict(
            conn.execute(
                select(Transaction).where(
                    Transaction.id == transaction_id,
                )
            )
            .mappings()
            .one()
        )
        allocation = dict(
            conn.execute(
                select(TransactionAllocation).where(
                    TransactionAllocation.transaction_id == transaction_id,
                )
            )
            .mappings()
            .one()
        )
        conn.execute(
            insert(Transaction),
            [
                {**original, "id": key_id, "transaction_kind": other_kind}
                for key_id in earlier_ids
            ],
        )
        conn.execute(
            insert(TransactionAllocation),
            [
                {**allocation, "id": uuid4(), "transaction_id": key_id}
                for key_id in earlier_ids
            ],
        )
        conn.execute(
            insert(ReimbursementPayment),
            [
                dict(
                    ledger_id=setup.access.ledger_id,
                    reimbursement_group_id=UUID(key),
                    transaction_id=key_id,
                    applied_amount=Decimal("1"),
                )
                for key_id in earlier_ids
            ],
        )
        conn.execute(
            update(ReimbursementGroup)
            .where(
                ReimbursementGroup.id == UUID(key),
            )
            .values(reimbursed_amount=Decimal("50"))
        )
    first = member(setup, key, transaction, "payments", json={"applied_amount": "1"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert len(body["payments"]) == 50
    assert transaction not in {row["transaction_id"] for row in body["payments"]}
    assert all(
        row["kind_warning"] is (other_kind != "reimbursement")
        for row in body["payments"]
    )
    assert body["kind_warning"] is (payment_kind != "reimbursement")
    assert body["reimbursed_amount"] == "51.0000"
    repeated = member(setup, key, transaction, "payments", json={"applied_amount": "1"})
    assert repeated.status_code == 200 and repeated.json() == body


@pytest.mark.parametrize("expense", [False, True])
def test_void_batches_all_affected_groups_with_bounded_queries(
    reimbursements: UploadSetup, expense: bool
) -> None:
    setup = reimbursements
    count = 205
    transaction = tx(
        setup, "0" if expense else str(count), "outflow" if expense else "inflow"
    )
    key = group(setup)
    group_ids = [UUID(key), *(uuid4() for _ in range(count - 1))]
    with setup.engine.begin() as conn:
        original = dict(
            conn.execute(
                select(ReimbursementGroup).where(
                    ReimbursementGroup.id == UUID(key),
                )
            )
            .mappings()
            .one()
        )
        if not expense:
            original.update(
                status="reimbursed",
                submitted_amount=Decimal("1"),
                reimbursed_amount=Decimal("1"),
            )
            conn.execute(
                update(ReimbursementGroup)
                .where(
                    ReimbursementGroup.id == UUID(key),
                )
                .values(
                    status="reimbursed",
                    submitted_amount=Decimal("1"),
                    reimbursed_amount=Decimal("1"),
                )
            )
        conn.execute(
            insert(ReimbursementGroup),
            [{**original, "id": group_id} for group_id in group_ids[1:]],
        )
        values = (
            dict(reimbursable_amount=Decimal("0"), claim_status="planned")
            if expense
            else dict(applied_amount=Decimal("1"))
        )
        conn.execute(
            insert(ReimbursementExpense if expense else ReimbursementPayment),
            [
                dict(
                    ledger_id=setup.access.ledger_id,
                    reimbursement_group_id=group_id,
                    transaction_id=UUID(transaction),
                    **values,
                )
                for group_id in group_ids
            ],
        )
    group_queries: list[str] = []
    total_queries: list[str] = []
    update_batch_sizes: list[int] = []
    audit_inserts: list[str] = []

    def observe(
        _conn: Any,
        _cursor: Any,
        sql: str,
        _parameters: Any,
        context: Any,
        _executemany: bool,
    ) -> None:
        if (
            sql.startswith("SELECT")
            and "FROM reimbursement_groups" in sql
            and "FOR UPDATE" in sql
        ):
            group_queries.append(sql)
        if (
            sql.startswith("SELECT")
            and "sum(reimbursement_payments.applied_amount)" in sql
        ):
            total_queries.append(sql)
        if sql.startswith("UPDATE reimbursement_groups"):
            update_batch_sizes.append(len(context.compiled_parameters))
        if sql.startswith("INSERT INTO audit_events"):
            audit_inserts.append(sql)

    engine = setup.app.state.provisioning_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = transaction_request(setup, "POST", transaction + "/void")
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert response.status_code == 200, response.text
    assert len(group_queries) == 4 and all("LIMIT" in sql for sql in group_queries)
    assert len(total_queries) == 3 and all("GROUP BY" in sql for sql in total_queries)
    assert update_batch_sizes == [100, 100, 5]
    assert len(audit_inserts) == 4  # Three group batches and the transaction void.
    with setup.engine.connect() as conn:
        groups = (
            conn.execute(
                select(ReimbursementGroup).where(
                    ReimbursementGroup.ledger_id == setup.access.ledger_id,
                )
            )
            .mappings()
            .all()
        )
        audits = (
            conn.execute(
                select(AuditEvent).where(
                    AuditEvent.ledger_id == setup.access.ledger_id,
                    AuditEvent.event_type == "reimbursement.recomputed",
                )
            )
            .mappings()
            .all()
        )
        members = conn.execute(
            select(ReimbursementExpense if expense else ReimbursementPayment).where(
                (ReimbursementExpense if expense else ReimbursementPayment).ledger_id
                == setup.access.ledger_id,
            )
        ).all()
    assert len(groups) == len(audits) == len(members) == count
    assert {row["resource_id"] for row in audits} == set(group_ids)
    assert all(row["reimbursed_amount"] == Decimal("0") for row in groups)
    assert all(row["status"] == ("open" if expense else "submitted") for row in groups)
    assert all(row["updated_at"] > original["updated_at"] for row in groups)
