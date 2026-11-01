"""Real PostgreSQL search, literal text, inclusive money and tenant isolation."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import delete, insert, update
from sqlalchemy.orm import Session
from test_evidence_schema_postgres import bundle
from test_report_ranges_postgres import ReportSetup, report_setup
from test_transaction_api_http import call
from transaction_api_support import AggregateSetup, snapshot_aggregate_database

from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import (
    EvidenceBundle,
    ReimbursementExpense,
    ReimbursementGroup,
    Transaction,
    TransactionEvidence,
)

pytest_plugins = ["transaction_support", "transaction_api_support"]
__all__ = ["report_setup"]


def rows(setup: AggregateSetup, params: Any = None) -> list[str]:
    response = call(setup, params=params)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return [row["id"] for row in response.json()["transactions"]]


@pytest.fixture
def search_case(
    report_setup: ReportSetup,
) -> Iterator[tuple[ReportSetup, dict[str, Any]]]:
    r = report_setup
    s = r.base
    ledger = s.pair.a.ledger_id
    method = s.payments.commit_method(ledger_id=ledger, type="cash")
    with s.engine.begin() as connection:
        merchant, _ = get_or_create_merchant_for_ledger(
            connection=connection, ledger_id=ledger, display_name="Café 商店%_ / Market"
        )
    expense = r.transaction(
        "12.0001",
        merchant_id=merchant,
        merchant_display_name="Café 商店%_ / Market",
        payment_method_id=method,
        allocations=((s.categories["a"][0], "6"), (s.categories["a"][3], "6.0001")),
    )
    plain = r.transaction("12.0000", merchant_display_name="Other Market")
    refund = r.transaction(
        "1", direction="inflow", transaction_kind="refund", merchant_display_name=None
    )
    payment = r.transaction(
        "5",
        direction="inflow",
        transaction_kind="reimbursement",
        merchant_display_name=None,
    )
    voided = r.transaction(
        "12.0001",
        status="voided",
        merchant_display_name="Café 商店%_ / Market",
        merchant_id=merchant,
    )
    r.transaction("12.0001", actor="b", merchant_display_name="Café 商店%_ / Market")
    group = r.group(
        [(expense, "12.0001", "submitted")],
        [(payment, "5")],
        status="partially_reimbursed",
    )
    # Two memberships and evidence links must still produce a single history row.
    r.group([(expense, "0", "personal")], [], status="cancelled")
    r.refund(expense, refund, "1")
    bundles = []
    with Session(s.engine) as session, session.begin():
        for _ in range(2):
            key = bundle(session, user_id=s.pair.a.user_id, ledger_id=ledger)
            bundles.append(key)
            session.execute(
                insert(TransactionEvidence).values(
                    transaction_id=expense, evidence_bundle_id=key, ledger_id=ledger
                )
            )
    try:
        yield (
            r,
            dict(
                expense=expense,
                plain=plain,
                refund=refund,
                payment=payment,
                voided=voided,
                merchant=merchant,
                method=method,
                group=group,
            ),
        )
    finally:
        with s.engine.begin() as connection:
            connection.execute(
                delete(TransactionEvidence).where(
                    TransactionEvidence.evidence_bundle_id.in_(bundles)
                )
            )
            connection.execute(
                delete(EvidenceBundle).where(EvidenceBundle.id.in_(bundles))
            )


def test_each_filter_and_combination(
    search_case: tuple[ReportSetup, dict[str, Any]],
) -> None:
    r, keys = search_case
    s = r.base

    def expected(*names: str) -> set[str]:
        return {str(keys[name]) for name in names}

    cases = [
        ({"merchant_id": str(keys["merchant"])}, expected("expense", "voided")),
        ({"merchant_q": "CAFÉ 商店"}, expected("expense", "voided")),
        ({"category_id": str(s.categories["a"][3])}, expected("expense")),
        ({"payment_method_id": str(keys["method"])}, expected("expense")),
        (
            {"date_from": "2026-08-15", "date_to": "2026-08-15"},
            expected("expense", "plain", "refund", "payment", "voided"),
        ),
        ({"date_to": "2026-08-14"}, set()),
        (
            {"amount_min": "12.0001", "amount_max": "12.0001"},
            expected("expense", "voided"),
        ),
        ({"amount_min": "12.0002"}, set()),
        ({"amount_max": "12"}, expected("plain", "refund", "payment")),
        ({"has_evidence": "true"}, expected("expense")),
        ({"has_evidence": "false"}, expected("plain", "refund", "payment", "voided")),
        ({"reimbursement": "any"}, expected("expense", "payment")),
        ({"reimbursement": "none"}, expected("plain", "refund", "voided")),
        ({"reimbursement": f"group:{keys['group']}"}, expected("expense", "payment")),
        (
            {"reimbursement": "status:partially_reimbursed"},
            expected("expense", "payment"),
        ),
        ({"reimbursement": "status:cancelled"}, expected("expense")),
        ({"refund_linked": "true"}, expected("expense", "refund")),
        ({"refund_linked": "false"}, expected("plain", "payment", "voided")),
    ]
    before = snapshot_aggregate_database(s.engine)
    for filters, matches in cases:
        found = rows(s, filters)
        assert set(found) == matches and len(found) == len(matches)
    combined = {
        key: value for filters, _ in cases[:5] for key, value in filters.items()
    }
    combined.update(
        amount_min="12.0001",
        amount_max="12.0001",
        has_evidence="true",
        reimbursement=f"group:{keys['group']}",
        refund_linked="true",
    )
    assert rows(s, combined) == [str(keys["expense"])]
    for field, own in (
        ("merchant_id", keys["merchant"]),
        ("category_id", s.categories["a"][3]),
        ("payment_method_id", keys["method"]),
    ):
        assert str(keys["expense"]) in rows(
            s, [(field, str(uuid4())), (field, str(own))]
        )
    assert snapshot_aggregate_database(s.engine) == before


@pytest.mark.parametrize(
    "q",
    ["%", "_", "/", "商店", "cAFé", "' OR 1=1 --", "%; DROP TABLE transactions; --"],
)
def test_literal_merchant_search(
    search_case: tuple[ReportSetup, dict[str, Any]], q: str
) -> None:
    r, keys = search_case
    result = rows(r.base, {"merchant_q": q})
    assert set(result) == (
        {str(keys["expense"]), str(keys["voided"])}
        if q in {"%", "_", "/", "商店", "cAFé"}
        else set()
    )


def test_pagination_voids_and_scope(
    search_case: tuple[ReportSetup, dict[str, Any]],
) -> None:
    r, keys = search_case
    s = r.base
    filters = {
        "merchant_id": str(keys["merchant"]),
        "amount_min": "12.0001",
        "limit": "1",
    }
    first = call(s, params=filters).json()
    second = call(s, params={**filters, "cursor": first["next_cursor"]}).json()
    assert [first["transactions"][0]["id"], second["transactions"][0]["id"]] == sorted(
        [str(keys["expense"]), str(keys["voided"])], reverse=True
    )
    assert second["next_cursor"] is None
    assert (
        call(
            s,
            params={**filters, "cursor": first["next_cursor"], "has_evidence": "true"},
        ).status_code
        == 422
    )
    assert rows(s, {**filters, "status": "confirmed"}) == [str(keys["expense"])]
    assert rows(s, {**filters, "status": "voided"}) == [str(keys["voided"])]
    with s.engine.begin() as connection:
        connection.execute(
            update(Transaction)
            .where(Transaction.id == keys["refund"])
            .values(status="voided")
        )
    assert rows(s, {"refund_linked": "true"}) == []


def test_foreign_ids_and_unrelated_user_do_not_match(
    search_case: tuple[ReportSetup, dict[str, Any]],
) -> None:
    r, keys = search_case
    s = r.base
    with s.engine.begin() as connection:
        merchant, _ = get_or_create_merchant_for_ledger(
            connection=connection,
            ledger_id=s.pair.b.ledger_id,
            display_name="Foreign merchant",
        )
    method = s.payments.commit_method(ledger_id=s.pair.b.ledger_id, type="cash")
    foreign_group = uuid4()
    with s.engine.begin() as connection:
        connection.execute(
            insert(ReimbursementGroup).values(
                id=foreign_group,
                ledger_id=s.pair.b.ledger_id,
                name="Foreign claim",
                currency="USD",
                created_by_user_id=s.pair.b.user_id,
            )
        )
    r.groups.add(foreign_group)
    foreign_transaction = r.transaction("1", actor="b")
    with s.engine.begin() as connection:
        connection.execute(
            insert(ReimbursementExpense).values(
                reimbursement_group_id=foreign_group,
                ledger_id=s.pair.b.ledger_id,
                transaction_id=foreign_transaction,
                reimbursable_amount=Decimal("1"),
            )
        )
    for field, value in (
        ("merchant_id", merchant),
        ("category_id", s.categories["b"][0]),
        ("payment_method_id", method),
    ):
        assert rows(s, {field: str(value)}) == rows(s, {field: str(uuid4())}) == []
    assert rows(s, {"reimbursement": f"group:{uuid4()}"}) == []
    assert rows(s, {"reimbursement": f"group:{foreign_group}"}) == []
    response = call(
        s,
        actor="b",
        ledger_id=s.pair.a.ledger_id,
        params={"reimbursement": f"group:{keys['group']}"},
    )
    absent = call(s, actor="b", ledger_id=uuid4())
    assert (
        response.status_code == absent.status_code == 404
        and response.content == absent.content
    )


@pytest.mark.parametrize(
    "params",
    [
        [("has_evidence", "true"), ("has_evidence", "false")],
        {"refund_linked": "1"},
        {"merchant_q": "x" * 256},
        {"merchant_q": "x" * 4097},
        {"amount_min": "1e2"},
        {"amount_min": "2", "amount_max": "1"},
        {"reimbursement": "status:x"},
        [("merchant_id", str(uuid4())) for _ in range(21)],
    ],
)
def test_invalid_search_http(
    transaction_api_setup: AggregateSetup, params: Any
) -> None:
    assert call(transaction_api_setup, params=params).status_code == 422


def test_maximum_combined_filters_fit_http_bound(
    transaction_api_setup: AggregateSetup,
) -> None:
    params = [
        (field, str(uuid4()))
        for field in ("merchant_id", "category_id", "payment_method_id")
        for _ in range(20)
    ]
    params += [
        ("merchant_q", "𐐀" * 255),
        ("amount_min", "0"),
        ("amount_max", "999999999999999.9999"),
    ]
    assert call(transaction_api_setup, params=params).status_code == 200
