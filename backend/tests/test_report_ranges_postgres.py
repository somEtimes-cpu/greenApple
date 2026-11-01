"""Formula examples through real scoped report readers and HTTP authorization."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, insert, update
from sqlalchemy.orm import Session
from tenant_support import assert_same_private_not_found, auth_headers
from test_monthly_report_service_postgres import seed
from transaction_api_support import AggregateSetup, snapshot_aggregate_database

from app.models import (
    Ledger,
    ReimbursementExpense,
    ReimbursementGroup,
    ReimbursementPayment,
    TransactionRelation,
)
from app.reports.contracts import ReportStateConflict
from app.reports.range_service import (
    get_cash_flow_report,
    get_merchant_spending_report,
    get_personal_spending_report,
)

pytest_plugins = ["transaction_support", "transaction_api_support"]


@dataclass
class ReportSetup:
    base: AggregateSetup
    groups: set[UUID] = field(default_factory=set)
    relations: set[UUID] = field(default_factory=set)

    def transaction(
        self, amount: str, *, day: date = date(2026, 8, 15), **changes: Any
    ) -> UUID:
        actor = changes.get("actor", "a")
        allocations = changes.pop(
            "allocations",
            ((self.base.categories[actor][0], amount),) if Decimal(amount) else (),
        )
        return seed(
            self.base,
            amount=Decimal(amount),
            occurred_on=day,
            allocations=allocations,
            **changes,
        )

    def refund(self, original: UUID, source: UUID, amount: str) -> UUID:
        key = uuid4()
        with self.base.engine.begin() as connection:
            connection.execute(
                insert(TransactionRelation).values(
                    id=key,
                    ledger_id=self.base.pair.a.ledger_id,
                    from_transaction_id=source,
                    to_transaction_id=original,
                    relation_type="refund_of",
                    amount=Decimal(amount),
                    user_confirmed=True,
                    created_by_user_id=self.base.pair.a.user_id,
                )
            )
        self.relations.add(key)
        return key

    def group(
        self,
        expenses: list[tuple[UUID, str, str]],
        payments: list[tuple[UUID, str]],
        *,
        status: str = "reimbursed",
    ) -> UUID:
        key = uuid4()
        ledger = self.base.pair.a.ledger_id
        with self.base.engine.begin() as connection:
            connection.execute(
                insert(ReimbursementGroup).values(
                    id=key,
                    ledger_id=ledger,
                    name="Synthetic report claim",
                    currency="USD",
                    status=status,
                    reimbursed_amount=sum(
                        (Decimal(value) for _, value in payments), Decimal(0)
                    ),
                    created_by_user_id=self.base.pair.a.user_id,
                )
            )
            for tx, amount, claim_status in expenses:
                connection.execute(
                    insert(ReimbursementExpense).values(
                        reimbursement_group_id=key,
                        transaction_id=tx,
                        ledger_id=ledger,
                        reimbursable_amount=Decimal(amount),
                        claim_status=claim_status,
                    )
                )
            for tx, amount in payments:
                connection.execute(
                    insert(ReimbursementPayment).values(
                        reimbursement_group_id=key,
                        transaction_id=tx,
                        ledger_id=ledger,
                        applied_amount=Decimal(amount),
                    )
                )
        self.groups.add(key)
        return key

    def report(
        self, view: str, first: date = date(2026, 8, 1), last: date = date(2026, 8, 31)
    ) -> dict[str, Any]:
        reader = {
            "cash-flow": get_cash_flow_report,
            "personal-spending": get_personal_spending_report,
            "merchants": get_merchant_spending_report,
        }[view]
        with Session(self.base.engine) as session:
            result = reader(
                access=self.base.access(),
                session=session,
                date_from=first,
                date_to=last,
            )
            assert not session.in_transaction()
            return result.model_dump(mode="json")


@pytest.fixture
def report_setup(transaction_api_setup: AggregateSetup) -> Iterator[ReportSetup]:
    setup = ReportSetup(transaction_api_setup)
    try:
        yield setup
    finally:
        with setup.base.engine.begin() as connection:
            connection.execute(
                delete(TransactionRelation).where(
                    TransactionRelation.id.in_(setup.relations)
                )
            )
            for model in (ReimbursementExpense, ReimbursementPayment):
                connection.execute(
                    delete(model).where(model.reimbursement_group_id.in_(setup.groups))
                )
            connection.execute(
                delete(ReimbursementGroup).where(
                    ReimbursementGroup.id.in_(setup.groups)
                )
            )


def test_cash_flow_and_adjusted_personal_spending_spec_formulas(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    expense = s.transaction("440.59")
    payment = s.transaction(
        "440.59",
        day=date(2026, 9, 1),
        direction="inflow",
        transaction_kind="reimbursement",
    )
    group = s.group([(expense, "440.59", "approved")], [(payment, "440.59")])
    before = snapshot_aggregate_database(s.base.engine)
    cash = s.report("cash-flow", last=date(2026, 10, 31))["currencies"][0]
    assert (cash["inflows"], cash["outflows"], cash["net"]) == (
        "440.5900",
        "440.5900",
        "0.0000",
    )
    assert [(m["month"], m["net"]) for m in cash["months"]] == [
        ("2026-08", "-440.5900"),
        ("2026-09", "440.5900"),
        ("2026-10", "0.0000"),
    ]
    personal = s.report("personal-spending")
    totals = personal["currencies"][0]
    assert (
        totals["gross"],
        totals["refunds"],
        totals["reimbursements"],
        totals["net"],
    ) == ("440.5900", "0.0000", "440.5900", "0.0000")
    assert personal["adjustments"] == [
        {
            "original_transaction_id": str(expense),
            "original_date": "2026-08-15",
            "currency": "USD",
            "amount": "440.5900",
            "relation_id": None,
            "group_id": str(group),
            "counterpart_transaction_id": None,
            "counterpart_date": "2026-09-01",
        }
    ]
    assert (
        s.report("personal-spending", date(2026, 9, 1), date(2026, 9, 30))["currencies"]
        == []
    )
    assert snapshot_aggregate_database(s.base.engine) == before


def test_linked_refund_formula_three_allocations_and_unclassified(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    a, b, _, fallback = s.base.categories["a"]
    original = s.transaction("60", allocations=((a, "10"), (b, "20"), (fallback, "30")))
    refund = s.transaction(
        "10", day=date(2026, 9, 1), direction="inflow", transaction_kind="refund"
    )
    relation = s.refund(original, refund, "10")
    body = s.report("personal-spending")
    lines = {row["category_id"]: row for row in body["currencies"][0]["categories"]}
    assert [lines[str(key)]["refunds"] for key in (a, b, fallback)] == [
        "1.6667",
        "3.3333",
        "5.0000",
    ]
    assert sum(Decimal(row["refunds"]) for row in lines.values()) == Decimal("10")
    assert lines[str(fallback)]["is_unclassified"]
    assert body["currencies"][0]["net"] == "50.0000"
    assert body["adjustments"][0]["relation_id"] == str(relation)
    assert body["adjustments"][0]["counterpart_date"] == "2026-09-01"
    assert body["adjustments"][0]["counterpart_transaction_id"] == str(refund)


def test_reimbursement_formula_uses_all_group_expenses_before_date_filter(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    ids = [
        s.transaction("1", day=day)
        for day in (date(2026, 7, 1), date(2026, 8, 1), date(2026, 8, 2))
    ]
    payment = s.transaction(
        "0.0002",
        day=date(2026, 9, 1),
        direction="inflow",
        transaction_kind="reimbursement",
    )
    s.group([(key, "1", "approved") for key in ids], [(payment, "0.0002")])
    all_dates = s.report("personal-spending", first=date(2026, 7, 1))
    expected = {str(key): "0.0001" for key in sorted(ids)[:2]}
    assert {
        row["original_transaction_id"]: row["amount"]
        for row in all_dates["adjustments"]
    } == expected
    august = s.report("personal-spending")
    assert {
        row["original_transaction_id"]: row["amount"] for row in august["adjustments"]
    } == {str(key): expected[str(key)] for key in ids[1:] if str(key) in expected}
    assert all_dates["currencies"][0]["reimbursements"] == "0.0002"


def test_reimbursement_formula_two_stage_allocation_split_and_overpayment(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    a, b, _, fallback = s.base.categories["a"]
    first = s.transaction("60", allocations=((a, "10"), (b, "20"), (fallback, "30")))
    second = s.transaction("20")
    payment = s.transaction(
        "45", day=date(2026, 9, 1), direction="inflow", transaction_kind="reimbursement"
    )
    s.group([(first, "10", "approved"), (second, "20", "approved")], [(payment, "45")])
    totals = s.report("personal-spending")["currencies"][0]
    assert (
        totals["reimbursements"],
        totals["unattributed_reimbursement"],
        totals["net"],
    ) == ("30.0000", "15.0000", "50.0000")
    lines = {row["category_id"]: row for row in totals["categories"]}
    assert [lines[str(key)]["reimbursements"] for key in (a, b, fallback)] == [
        "21.6667",
        "3.3333",
        "5.0000",
    ]
    assert not totals["over_adjusted"]


@pytest.mark.parametrize(
    "excluded", ["personal", "rejected", "voided", "transfer", "zero"]
)
def test_reimbursement_formula_excludes_ineligible_weights(
    report_setup: ReportSetup, excluded: str
) -> None:
    s = report_setup
    included = s.transaction("2")
    excluded_tx = s.transaction(
        "10",
        status="voided" if excluded == "voided" else "confirmed",
        transaction_kind="transfer" if excluded == "transfer" else "purchase",
    )
    payment = s.transaction("3", direction="inflow", transaction_kind="reimbursement")
    s.group(
        [
            (included, "2", "approved"),
            (
                excluded_tx,
                "0" if excluded == "zero" else "10",
                excluded if excluded in {"personal", "rejected"} else "approved",
            ),
        ],
        [(payment, "3")],
    )
    body = s.report("personal-spending")
    assert body["currencies"][0]["reimbursements"] == "2.0000"
    assert body["currencies"][0]["unattributed_reimbursement"] == "1.0000"
    assert [row["original_transaction_id"] for row in body["adjustments"]] == [
        str(included)
    ]


@pytest.mark.parametrize(
    "case",
    [
        "voided_refund",
        "voided_payment",
        "voided_original",
        "cancelled_group",
        "transfer_refund",
        "transfer_payment",
    ],
)
def test_voided_and_transfer_adjustments_excluded(
    report_setup: ReportSetup, case: str
) -> None:
    s = report_setup
    original = s.transaction(
        "10", status="voided" if case == "voided_original" else "confirmed"
    )
    is_refund = case.endswith("refund")
    source = s.transaction(
        "10",
        direction="inflow",
        status="voided" if case in {"voided_refund", "voided_payment"} else "confirmed",
        transaction_kind="transfer"
        if case.startswith("transfer")
        else "refund"
        if is_refund
        else "reimbursement",
    )
    if is_refund:
        s.refund(original, source, "10")
    else:
        s.group(
            [(original, "10", "approved")],
            [(source, "10")],
            status="cancelled" if case == "cancelled_group" else "reimbursed",
        )
    body = s.report("personal-spending")
    assert body["adjustments"] == []
    assert all(
        row["refunds"] == row["reimbursements"] == "0.0000"
        for row in body["currencies"]
    )


def test_combined_credit_formula_exposes_negative_net(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    original = s.transaction("1")
    refund = s.transaction("1", direction="inflow", transaction_kind="refund")
    payment = s.transaction("1", direction="inflow", transaction_kind="reimbursement")
    s.refund(original, refund, "1")
    s.group([(original, "1", "approved")], [(payment, "1")])
    totals = s.report("personal-spending")["currencies"][0]
    assert totals["net"] == "-1.0000" and totals["over_adjusted"]


def test_reimbursement_formula_no_eligible_expenses_keeps_excess_visible(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    original = s.transaction("10")
    payment = s.transaction("12", direction="inflow", transaction_kind="reimbursement")
    s.group([(original, "10", "rejected")], [(payment, "12")])
    body = s.report("personal-spending")
    totals = body["currencies"][0]
    assert totals["net"] == "10.0000"
    assert totals["reimbursements"] == "0.0000"
    assert totals["unattributed_reimbursement"] == "12.0000"
    assert body["adjustments"] == []


def test_adjustment_counterpart_validation_includes_out_of_range_payments(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    original = s.transaction("10")
    payment = s.transaction(
        "10",
        day=date(2026, 9, 1),
        direction="inflow",
        transaction_kind="reimbursement",
        allocations=(),
    )
    s.group([(original, "10", "approved")], [(payment, "10")])
    with pytest.raises(ReportStateConflict):
        s.report("personal-spending")


def test_cash_flow_formula_transfers_voids_currency_and_local_date(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    s.transaction(
        "0.0001",
        day=date(2026, 8, 31),
        occurred_at=datetime(2026, 9, 1, 4, 30, tzinfo=UTC),
    )
    s.transaction(
        "0.0002", day=date(2026, 9, 1), direction="inflow", transaction_kind="income"
    )
    s.transaction("100", direction="inflow", transaction_kind="transfer")
    s.transaction("80", transaction_kind="transfer")
    s.transaction("999", status="voided")
    s.transaction("999", direction="inflow", transaction_kind="income", status="voided")
    s.transaction("2", currency="EUR")
    before = s.report("cash-flow")
    usd = next(row for row in before["currencies"] if row["currency"] == "USD")
    assert (
        usd["inflows"],
        usd["outflows"],
        usd["net"],
        usd["transfers_in"],
        usd["transfers_out"],
    ) == ("0.0000", "0.0001", "-0.0001", "100.0000", "80.0000")
    with s.base.engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == s.base.pair.a.ledger_id)
            .values(timezone="Pacific/Kiritimati")
        )
    assert s.report("cash-flow") == before
    assert s.report("personal-spending")["currencies"][1]["gross"] == "0.0001"


@pytest.mark.parametrize("view", ["cash-flow", "personal-spending", "merchants"])
def test_reports_tenancy_roles_and_no_writes(
    report_setup: ReportSetup, view: str
) -> None:
    s, setup = report_setup, report_setup.base
    s.transaction("1")
    s.transaction("987", actor="b")
    params = {"date_from": "2026-08-01", "date_to": "2026-08-31"}
    for tenant, other, expected in (
        (setup.pair.a, setup.pair.b, "1.0000"),
        (setup.pair.b, setup.pair.a, "987.0000"),
    ):
        headers = auth_headers(setup.token_for(subject=tenant.subject))
        path = f"/api/v1/ledgers/{tenant.ledger_id}/reports/{view}"
        before = snapshot_aggregate_database(setup.engine)
        response = setup.client.get(path, params=params, headers=headers)
        assert response.status_code == 200, response.text
        currency = response.json()["currencies"][0]
        values = currency["merchants"][0] if view == "merchants" else currency
        assert values["outflows" if view == "cash-flow" else "gross"] == expected
        assert response.headers["cache-control"] == "no-store"
        denied = setup.client.get(
            f"/api/v1/ledgers/{other.ledger_id}/reports/{view}",
            params=params,
            headers=headers,
        )
        missing = setup.client.get(
            f"/api/v1/ledgers/{uuid4()}/reports/{view}", params=params, headers=headers
        )
        assert_same_private_not_found(denied, missing)
        assert snapshot_aggregate_database(setup.engine) == before
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    roles: tuple[Literal["owner", "editor", "viewer"], ...] = (
        "owner",
        "editor",
        "viewer",
    )
    for role in roles:
        setup.scenario.commit_role_change(
            user_id=setup.pair.b.user_id, ledger_id=shared, role=role
        )
        response = setup.client.get(
            f"/api/v1/ledgers/{shared}/reports/{view}",
            params=params,
            headers=auth_headers(setup.token_for(subject=setup.pair.b.subject)),
        )
        assert response.status_code == 200
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.b.user_id, ledger_id=shared
    )
    assert (
        setup.client.get(
            f"/api/v1/ledgers/{shared}/reports/{view}",
            params=params,
            headers=auth_headers(setup.token_for(subject=setup.pair.b.subject)),
        ).status_code
        == 404
    )


@pytest.mark.parametrize("view", ["cash-flow", "personal-spending", "merchants"])
@pytest.mark.parametrize(
    "query",
    [
        "",
        "date_from=2026-08-01",
        "date_from=2026-02-30&date_to=2026-09-01",
        "date_from=2026-09-02&date_to=2026-09-01",
        "date_from=2024-09-01&date_to=2026-09-01",
        "date_from=2026-08-01&date_to=2026-09-01&extra=x",
        "date_from=2026-08-01&date_from=2026-09-01&date_to=2026-09-01",
    ],
)
def test_reports_range_validation_after_authorization(
    report_setup: ReportSetup, view: str, query: str
) -> None:
    setup = report_setup.base
    path = f"/api/v1/ledgers/{setup.pair.a.ledger_id}/reports/{view}?{query}"
    assert setup.client.get(path).status_code == 401
    assert (
        setup.client.get(
            path, headers=auth_headers(setup.token_for(subject=setup.pair.b.subject))
        ).status_code
        == 404
    )
    response = setup.client.get(
        path, headers=auth_headers(setup.token_for(subject=setup.pair.a.subject))
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("view", ["cash-flow", "personal-spending", "merchants"])
def test_reports_inconsistent_allocations_fail_closed(
    report_setup: ReportSetup, view: str
) -> None:
    s = report_setup
    s.transaction("1", allocations=())
    with pytest.raises(ReportStateConflict):
        s.report(view)


def test_adjustment_cap_preserves_complete_totals(report_setup: ReportSetup) -> None:
    s = report_setup
    original = s.transaction("201")
    for _ in range(201):
        source = s.transaction("1", direction="inflow", transaction_kind="refund")
        s.refund(original, source, "1")
    body = s.report("personal-spending")
    assert body["truncated"] and len(body["adjustments"]) == 200
    assert body["currencies"][0]["refunds"] == "201.0000"
    assert body["currencies"][0]["net"] == "0.0000"
    assert body == s.report("personal-spending")


@pytest.mark.parametrize("view", ["cash-flow", "personal-spending", "merchants"])
def test_report_queries_are_scoped_and_constant_count(
    report_setup: ReportSetup, view: str
) -> None:
    s = report_setup
    s.transaction("987", actor="b", allocations=())
    counts: list[int] = []

    def observe(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        sql = " ".join(statement.lower().split())
        if not sql.startswith(("select", "with")) or "transactions" not in sql:
            return
        counts[-1] += 1
        assert s.base.pair.a.ledger_id in parameters.values()
        for table in (
            "transactions",
            "transaction_allocations",
            "categories",
            "reimbursement_groups",
            "reimbursement_expenses",
            "reimbursement_payments",
            "transaction_relations",
            "merchants",
        ):
            if re.search(rf"\b(?:from|join) {table}\b", sql):
                assert re.search(rf"{table}\.ledger_id\s*=", sql)
        assert "transactions.notes" not in sql and "for update" not in sql
        settings = connection.exec_driver_sql(
            "SELECT current_setting('transaction_isolation'), "
            "current_setting('transaction_read_only'), "
            "current_setting('statement_timeout')"
        ).one()
        assert tuple(settings) == ("repeatable read", "on", "10s")

    event.listen(s.base.engine, "after_cursor_execute", observe)
    try:
        for size in (1, 10):
            for _ in range(1 if size == 1 else 9):
                s.transaction("1")
            counts.append(0)
            body = s.report(view)
            currency = body["currencies"][0]
            values = currency["merchants"][0] if view == "merchants" else currency
            assert (
                values["outflows" if view == "cash-flow" else "gross"] == f"{size}.0000"
            )
    finally:
        event.remove(s.base.engine, "after_cursor_execute", observe)
    assert counts[0] == counts[1] > 0


def test_merchant_net_reuses_original_period_attribution(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    old = s.transaction(
        "10.0000", day=date(2026, 7, 1), merchant_display_name="Outside range"
    )
    first = s.transaction("10.0000", merchant_display_name="Travel")
    second = s.transaction("0.0001", merchant_display_name="Unmatched")
    refund = s.transaction(
        "1.0001", day=date(2026, 9, 1), direction="inflow", transaction_kind="refund"
    )
    payment = s.transaction(
        "30.0000",
        day=date(2026, 9, 2),
        direction="inflow",
        transaction_kind="reimbursement",
    )
    s.refund(first, refund, "1.0001")
    s.group(
        [(first, "10.0000", "approved"), (old, "10.0000", "approved")],
        [(payment, "30.0000")],
    )
    s.transaction("999", transaction_kind="transfer", merchant_display_name="Transfer")
    s.transaction("999", status="voided", merchant_display_name="Void")
    s.transaction("999", actor="b", merchant_display_name="Foreign")
    body = s.report("merchants")
    rows = body["currencies"][0]["merchants"]
    assert [
        (row["name"], row["gross"], row["refunds"], row["reimbursements"], row["net"])
        for row in rows
    ] == [
        ("Unmatched", "0.0001", "0.0000", "0.0000", "0.0001"),
        ("Travel", "10.0000", "1.0001", "10.0000", "-1.0001"),
    ]
    assert rows[1]["over_adjusted"] and not body["currencies"][0]["truncated"]
    assert second is not None


def test_merchants_cap_deterministic_ties_and_unknown(
    report_setup: ReportSetup,
) -> None:
    s = report_setup
    for index in range(21):
        s.transaction("1", merchant_display_name=f"Shop {index:02d}")
    s.transaction("2", merchant_display_name=None)
    body = s.report("merchants")
    currency = body["currencies"][0]
    assert currency["truncated"] and len(currency["merchants"]) == 20
    assert currency["merchants"][0]["name"] == "Unknown merchant"
    assert currency["merchants"][-1]["name"] == "Shop 18"
    assert body == s.report("merchants")
    assert (
        s.report("merchants", date(2026, 9, 1), date(2026, 9, 30))["currencies"] == []
    )
