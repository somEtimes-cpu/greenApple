"""Synthetic financial exports reconcile with reporting and independently scoped SQL."""

import csv
import io
from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, event, func, insert, select, update
from sqlalchemy.orm import Session
from test_evidence_schema_postgres import bundle
from test_report_ranges_postgres import ReportSetup, report_setup

from app.exports import service
from app.models import (
    AuditEvent,
    Category,
    EvidenceBundle,
    LedgerMembership,
    Transaction,
    TransactionEvidence,
    TransactionItem,
)

__all__ = ["report_setup"]
pytest_plugins = ["transaction_support", "transaction_api_support"]


@pytest.fixture
def exports(report_setup: ReportSetup) -> Iterator[ReportSetup]:
    s = report_setup
    try:
        yield s
    finally:
        with s.base.engine.begin() as connection:
            for model in (TransactionItem, TransactionEvidence, EvidenceBundle):
                connection.execute(
                    delete(model).where(model.ledger_id == s.base.pair.a.ledger_id)
                )
            connection.execute(
                delete(AuditEvent).where(
                    AuditEvent.ledger_id.in_(
                        [
                            s.base.pair.a.ledger_id,
                            s.base.pair.b.ledger_id,
                            s.base.pair.shared_ledger_id,
                        ]
                    ),
                    AuditEvent.event_type == "ledger.transactions_exported",
                )
            )


def download(
    s: ReportSetup,
    format: str = "json",
    *,
    actor: str = "a",
    ledger: UUID | None = None,
    query: dict[str, str] | None = None,
    **params: str,
) -> httpx.Response:
    tenant = s.base.pair.a if actor == "a" else s.base.pair.b
    return cast(
        httpx.Response,
        s.base.client.get(
            f"/api/v1/ledgers/{ledger or tenant.ledger_id}/exports/transactions",
            params={
                "format": format,
                "date_from": "2026-08-01",
                "date_to": "2026-08-31",
                **params,
                **(query or {}),
            },
            headers={
                "Authorization": "Bearer " + s.base.token_for(subject=tenant.subject)
            },
        ),
    )


def csv_rows(response: httpx.Response) -> list[dict[str, str]]:
    assert response.status_code == 200
    return list(csv.DictReader(io.StringIO(response.text, newline="")))


@pytest.mark.parametrize("format", ["csv", "json"])
def test_export_reconciles_by_currency_direction_with_reports_and_sql(
    exports: ReportSetup, format: str
) -> None:
    s = exports
    a, b, inflow, fallback = s.base.categories["a"]
    s.transaction("1.2345", allocations=((a, "0.1001"), (b, "1.1344")))
    s.transaction("0.0001", allocations=((fallback, "0.0001"),))
    s.transaction(
        "7.5000",
        direction="inflow",
        transaction_kind="income",
        allocations=((inflow, "7.5000"),),
    )
    s.transaction("2.2000", direction="inflow", transaction_kind="transfer")
    s.transaction("3.3000", transaction_kind="transfer")
    s.transaction("0")
    s.transaction("4.4444", currency="EUR")
    s.transaction("999.0000", status="voided")
    s.transaction("777.0000", day=date(2026, 9, 1))
    s.transaction("666.0000", actor="b")
    response = download(s, format)
    assert response.status_code == 200
    sums: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    if format == "csv":
        rows = csv_rows(response)
        assert list(rows[0]) == list(service.CSV_HEADER)
        for row in rows:
            sums[(row["currency"], row["direction"])] += Decimal(
                row["allocation_amount"]
            )
        assert sum(
            Decimal(row["amount"])
            for row in rows
            if row["transaction_id"] == rows[0]["transaction_id"]
        ) >= Decimal(rows[0]["amount"])
    else:
        for row in response.json()["transactions"]:
            total = sum((Decimal(a["amount"]) for a in row["allocations"]), Decimal(0))
            assert total == Decimal(row["amount"])
            sums[(row["currency"], row["direction"])] += total
    report = s.report("cash-flow")
    expected = {}
    for currency in report["currencies"]:
        expected[(currency["currency"], "inflow")] = Decimal(
            currency["inflows"]
        ) + Decimal(currency["transfers_in"])
        expected[(currency["currency"], "outflow")] = Decimal(
            currency["outflows"]
        ) + Decimal(currency["transfers_out"])
    with s.base.engine.connect() as connection:
        sql = connection.execute(
            select(
                Transaction.currency,
                Transaction.direction,
                func.sum(Transaction.amount),
            )
            .where(
                Transaction.ledger_id == s.base.pair.a.ledger_id,
                Transaction.status == "confirmed",
                Transaction.occurred_on.between(date(2026, 8, 1), date(2026, 8, 31)),
            )
            .group_by(Transaction.currency, Transaction.direction)
        )
        direct = {(currency, direction): amount for currency, direction, amount in sql}
    for key in expected.keys() | sums.keys() | direct.keys():
        assert (
            sums.get(key, Decimal(0))
            == expected.get(key, Decimal(0))
            == direct.get(key, Decimal(0))
        )


@pytest.mark.parametrize("format", ["csv", "json"])
def test_export_headers_empty_and_voided(exports: ReportSetup, format: str) -> None:
    s = exports
    response = download(s, format)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert (
        response.headers["content-disposition"]
        == f'attachment; filename="transactions-2026-08-01-2026-08-31.{format}"'
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-type"].startswith(
        "text/csv" if format == "csv" else "application/json"
    )
    assert "content-length" not in response.headers
    assert (
        csv_rows(response) == []
        if format == "csv"
        else response.json() == {"transactions": []}
    )
    tx = s.transaction("12.0001", status="voided")
    excluded = download(s, format)
    assert str(tx) not in excluded.text
    included = download(s, format, include_voided="true")
    assert (
        str(tx) in included.text
        and "12.0001" in included.text
        and "voided" in included.text
    )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_export_members_allowed_and_neutral_foreign_404(
    exports: ReportSetup, role: str
) -> None:
    s = exports
    tx = s.transaction("12")
    ledger = s.base.pair.a.ledger_id
    with s.base.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(LedgerMembership.ledger_id == ledger)
            .values(role=role)
        )
    assert str(tx) in download(s).text
    foreign = download(s, actor="b", ledger=ledger)
    missing = download(s, actor="b", ledger=uuid4())
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    assert foreign.headers["cache-control"] == "no-store"
    assert str(tx) not in foreign.text
    # Existing editor/viewer membership in a shared ledger is accepted, too.
    assert (
        download(s, actor="b", ledger=s.base.pair.shared_ledger_id).status_code == 200
    )
    with s.base.engine.begin() as connection:
        connection.execute(
            delete(LedgerMembership).where(LedgerMembership.ledger_id == ledger)
        )
    assert download(s, ledger=ledger).status_code == 404


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2020-08-01"},
        {"date_to": "2026-07-31"},
        {"date_from": "20260801"},
        {"date_to": "bad"},
        {"format": "xml"},
        {"include_voided": "1"},
        {"unexpected": "x"},
    ],
)
def test_export_query_boundary(exports: ReportSetup, params: dict[str, str]) -> None:
    response = download(exports, query=params)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"


def test_export_auth_missing_and_duplicate_query(exports: ReportSetup) -> None:
    s = exports
    path = f"/api/v1/ledgers/{s.base.pair.a.ledger_id}/exports/transactions"
    assert s.base.client.get(path).status_code == 401
    headers = {
        "Authorization": "Bearer " + s.base.token_for(subject=s.base.pair.a.subject)
    }
    assert s.base.client.get(path, headers=headers).status_code == 422
    query = "?format=csv&format=json&date_from=2026-08-01&date_to=2026-08-31"
    assert s.base.client.get(path + query, headers=headers).status_code == 422


@pytest.mark.parametrize("format", ["csv", "json"])
@pytest.mark.parametrize(
    "cap", ["MAX_EXPORT_ROWS", "MAX_NESTED_ROWS", "MAX_EXPORT_BYTES"]
)
def test_export_caps_are_422_before_download(
    exports: ReportSetup, monkeypatch: pytest.MonkeyPatch, format: str, cap: str
) -> None:
    s = exports
    a, b, *_ = s.base.categories["a"]
    s.transaction("3", allocations=((a, "1"), (b, "2")))
    s.transaction("1")
    monkeypatch.setattr(service, cap, 1)
    response = download(s, format)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "export_too_large"
    assert "smaller date range" in response.text
    assert "content-disposition" not in response.headers
    with s.base.engine.connect() as connection:
        assert not connection.scalar(
            select(AuditEvent.id).where(
                AuditEvent.ledger_id == s.base.pair.a.ledger_id,
                AuditEvent.event_type == "ledger.transactions_exported",
            )
        )


def test_csv_allocation_rows_have_their_own_cap(
    exports: ReportSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = exports
    a, b, *_ = s.base.categories["a"]
    s.transaction("3", allocations=((a, "1"), (b, "2")))
    monkeypatch.setattr(service, "MAX_EXPORT_ROWS", 1)
    assert download(s, "csv").status_code == 422
    assert download(s, "json").status_code == 200


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_escaping_in_every_text_column(
    exports: ReportSetup, prefix: str
) -> None:
    s = exports
    label = prefix + 'Synthetic,"test"\nnext'
    category = s.base.categories["a"][0]
    with s.base.engine.begin() as connection:
        connection.execute(
            update(Category).where(Category.id == category).values(name=label)
        )
    payment = s.base.payments.commit_method(
        ledger_id=s.base.pair.a.ledger_id, type="cash", nickname=label
    )
    s.transaction(
        "0.1001", merchant_display_name=label, notes=label, payment_method_id=payment
    )
    row = csv_rows(download(s, "csv"))[0]
    for key in ("merchant", "notes", "payment_method_nickname", "category"):
        assert row[key] == "'" + label
    data = download(s).json()["transactions"][0]
    assert data["merchant"] == data["notes"] == label
    assert row["amount"] == row["allocation_amount"] == "0.1001"


def test_json_nested_data_evidence_and_content_free_audit(
    exports: ReportSetup, caplog: pytest.LogCaptureFixture
) -> None:
    s = exports
    tx = s.transaction("10", notes="Synthetic export note sentinel")
    refund = s.transaction("2", direction="inflow", transaction_kind="refund")
    s.refund(tx, refund, "2")
    payment = s.transaction("2", direction="inflow", transaction_kind="reimbursement")
    s.group([(tx, "8", "approved")], [(payment, "2")], status="partially_reimbursed")
    ledger = s.base.pair.a.ledger_id
    with Session(s.base.engine) as session, session.begin():
        evidence = bundle(session, user_id=s.base.pair.a.user_id, ledger_id=ledger)
        session.add(
            TransactionEvidence(
                ledger_id=ledger, transaction_id=tx, evidence_bundle_id=evidence
            )
        )
        session.add(
            TransactionItem(
                ledger_id=ledger,
                transaction_id=tx,
                item_order=0,
                raw_description="Synthetic item",
                quantity=Decimal("0.1234"),
                total_amount=Decimal("10"),
            )
        )
    response = download(s)
    rows = {row["transaction_id"]: row for row in response.json()["transactions"]}
    row = rows[str(tx)]
    assert row["evidence_count"] == 1
    assert row["items"][0]["quantity"] == "0.1234"
    assert row["relations"][0]["amount"] == "2.0000"
    assert row["reimbursement_memberships"][0]["reimbursable_amount"] == "8.0000"
    assert (
        rows[str(payment)]["reimbursement_memberships"][0]["applied_amount"] == "2.0000"
    )
    assert not any(
        key in response.text
        for key in ("storage_key", "normalized_candidate", "auth_subject")
    )
    with s.base.engine.connect() as connection:
        audit = (
            connection.execute(
                select(AuditEvent).where(
                    AuditEvent.ledger_id == ledger,
                    AuditEvent.event_type == "ledger.transactions_exported",
                )
            )
            .mappings()
            .one()
        )
    assert audit["resource_type"] == "ledger" and audit["resource_id"] == ledger
    assert audit["metadata_json"] is None
    assert "Synthetic export note sentinel" not in caplog.text


def test_export_invalid_allocation_sum_fails_closed(exports: ReportSetup) -> None:
    s = exports
    s.transaction("2", allocations=((s.base.categories["a"][0], "1"),))
    response = download(s)
    assert response.status_code == 409
    assert "content-disposition" not in response.headers


def test_export_429_and_rate_store_outage(exports: ReportSetup) -> None:
    s = exports
    store = AsyncMock()
    store.eval.return_value = 42
    cast(FastAPI, s.base.client.app).state.rate_limit_store = store
    limited = download(s)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "42"
    assert limited.headers["cache-control"] == "no-store"
    cast(FastAPI, s.base.client.app).state.rate_limit_store = None
    assert download(s).status_code == 503


def test_export_queries_scoped_and_batched(exports: ReportSetup) -> None:
    s = exports
    for _ in range(4):
        s.transaction("1")
    statements: list[tuple[str, Any]] = []

    def capture(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("SELECT") or statement.startswith("WITH"):
            statements.append((statement, parameters))

    event.listen(s.base.engine, "before_cursor_execute", capture)
    try:
        access = s.base.access()
        statements.clear()
        with Session(s.base.engine) as session:
            spool = service.prepare_export(
                session=session,
                access=access,
                format="json",
                date_from=date(2026, 8, 1),
                date_to=date(2026, 8, 31),
            )
            assert not session.in_transaction()
            spool.close()
    finally:
        event.remove(s.base.engine, "before_cursor_execute", capture)
    assert len(statements) == 11
    for sql, parameters in statements:
        assert "ledger_id" in sql
        assert s.base.pair.a.ledger_id in parameters.values()


def test_relation_copies_count_towards_nested_cap(
    exports: ReportSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = exports
    expense = s.transaction("2")
    refund = s.transaction("1", direction="inflow", transaction_kind="refund")
    s.refund(expense, refund, "1")
    # Two allocations and a relation under each parent require four nested rows.
    monkeypatch.setattr(service, "MAX_NESTED_ROWS", 3)
    assert download(s).status_code == 422
    monkeypatch.setattr(service, "MAX_NESTED_ROWS", 4)
    assert download(s).status_code == 200


def test_audit_failure_closes_spool_and_publishes_no_content(
    exports: ReportSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = exports
    s.transaction("1", notes="Synthetic content must not escape")
    spool = io.BytesIO()
    monkeypatch.setattr(service, "SpooledTemporaryFile", lambda **kwargs: spool)

    def fail(**kwargs: Any) -> None:
        raise RuntimeError("Synthetic private error")

    monkeypatch.setattr(service, "insert_resource_audit", fail)
    response = download(s)
    assert response.status_code == 500
    assert spool.closed
    assert "Synthetic" not in response.text
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("field", ["notes", "item"])
def test_stored_text_is_bounded_before_loading_records(
    exports: ReportSetup, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    s = exports
    tx = s.transaction("1", notes="x" * 101 if field == "notes" else None)
    if field == "item":
        with s.base.engine.begin() as connection:
            connection.execute(
                insert(TransactionItem).values(
                    ledger_id=s.base.pair.a.ledger_id,
                    transaction_id=tx,
                    item_order=0,
                    raw_description="x" * 101,
                )
            )
    monkeypatch.setattr(service, "MAX_EXPORT_BYTES", 100)

    def must_not_load(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Oversized text must fail before loading records")

    monkeypatch.setattr(service, "_batch", must_not_load)
    assert download(s).status_code == 422
