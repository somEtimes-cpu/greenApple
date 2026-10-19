import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal, Inexact, Rounded, localcontext
from importlib import import_module
from threading import Event, get_ident
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, insert, update
from sqlalchemy.orm import Session
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from app.models import Category, Ledger, TransactionAllocation
from app.reports.contracts import MonthlyReport

pytest_plugins = ["transaction_support", "transaction_api_support"]


def seed(
    setup: AggregateSetup,
    *,
    allocations: tuple[tuple[UUID, str], ...] = (),
    actor: str = "a",
    **changes: Any,
) -> UUID:
    key = setup.commit_parent(actor, **{"occurred_on": date(2026, 9, 15), **changes})
    ledger_id = setup.pair.a.ledger_id if actor == "a" else setup.pair.b.ledger_id
    for category_id, amount in allocations:
        child = uuid4()
        with setup.engine.begin() as connection:
            connection.execute(
                insert(TransactionAllocation).values(
                    id=child,
                    ledger_id=ledger_id,
                    transaction_id=key,
                    category_id=category_id,
                    amount=Decimal(amount),
                    source="user",
                    confidence=None,
                    user_confirmed=True,
                )
            )
        setup.ownership.allocations.add(child)
    return key


def report(
    setup: AggregateSetup, month: str = "2026-09", actor: str = "a"
) -> dict[str, Any]:
    service = import_module("app.reports.service")
    access = setup.access(actor)
    with Session(setup.engine) as session:
        detached = service.get_monthly_report(
            access=access, session=session, month=month
        )
        ensure(isinstance(detached, MonthlyReport) and not session.in_transaction())
    return cast(dict[str, Any], detached.model_dump(mode="json"))


def category(
    key: UUID,
    name: str,
    scope: str,
    inflows: str,
    outflows: str,
    net: str,
    *,
    active: bool = True,
    unclassified: bool = False,
) -> dict[str, Any]:
    return {
        "category_id": str(key),
        "name": name,
        "direction_scope": scope,
        "is_active": active,
        "is_unclassified": unclassified,
        "inflows": inflows,
        "outflows": outflows,
        "net": net,
    }


@private_transaction_failures
def test_monthly_report_totals_and_splits(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    shared, outflow, inflow, fallback = setup.categories["a"]
    seed(setup, amount=Decimal("0.1000"), allocations=((outflow, "0.1000"),))
    seed(
        setup,
        amount=Decimal("0.2000"),
        allocations=((shared, "0.0500"), (fallback, "0.1500")),
    )
    for kind, amount, key in (
        ("income", "1.0000", shared),
        ("refund", "0.0250", shared),
        ("reimbursement", "0.0750", inflow),
        ("adjustment", "0.0002", shared),
    ):
        seed(
            setup,
            direction="inflow",
            transaction_kind=kind,
            amount=Decimal(amount),
            allocations=((key, amount),),
        )
    seed(
        setup,
        transaction_kind="adjustment",
        amount=Decimal("0.0001"),
        allocations=((fallback, "0.0001"),),
    )
    seed(setup, amount=Decimal("0"))
    seed(setup, currency="EUR", amount=Decimal("2"), allocations=((shared, "2"),))
    seed(setup, currency="JPY", amount=Decimal("0"))
    seed(
        setup,
        currency="ZZZ",
        direction="inflow",
        transaction_kind="income",
        amount=Decimal("0.3"),
        allocations=((shared, "0.3"),),
    )
    # Deliberately incomplete excluded parents must not poison the report.
    for direction in ("inflow", "outflow"):
        seed(setup, transaction_kind="transfer", direction=direction)
    seed(setup, status="voided")
    for day in (date(2026, 8, 31), date(2026, 10, 1)):
        setup.commit_parent(occurred_on=day)
    seed(setup, actor="b", amount=Decimal("999"))
    with setup.engine.begin() as connection:
        connection.execute(
            update(Category)
            .where(Category.ledger_id == setup.pair.a.ledger_id, Category.id == shared)
            .values(name="Renamed shared category", is_active=False)
        )
    before = snapshot_aggregate_database(setup.engine)
    body = report(setup)
    expected_categories = [
        category(
            shared,
            "Renamed shared category",
            "both",
            "1.0252",
            "0.0500",
            "0.9752",
            active=False,
        ),
        category(
            outflow,
            "Private outflow category",
            "outflow",
            "0.0000",
            "0.1000",
            "-0.1000",
        ),
        category(
            inflow, "Private inflow category", "inflow", "0.0750", "0.0000", "0.0750"
        ),
        category(
            fallback,
            "Unclassified",
            "both",
            "0.0000",
            "0.1501",
            "-0.1501",
            unclassified=True,
        ),
    ]
    ensure(
        body
        == {
            "month": "2026-09",
            "transaction_count": "11",
            "currencies": [
                {
                    "currency": "EUR",
                    "transaction_count": "1",
                    "inflows": "0.0000",
                    "outflows": "2.0000",
                    "net": "-2.0000",
                    "categories": [
                        category(
                            shared,
                            "Renamed shared category",
                            "both",
                            "0.0000",
                            "2.0000",
                            "-2.0000",
                            active=False,
                        )
                    ],
                },
                {
                    "currency": "JPY",
                    "transaction_count": "1",
                    "inflows": "0.0000",
                    "outflows": "0.0000",
                    "net": "0.0000",
                    "categories": [],
                },
                {
                    "currency": "USD",
                    "transaction_count": "8",
                    "inflows": "1.1002",
                    "outflows": "0.3001",
                    "net": "0.8001",
                    "categories": sorted(
                        expected_categories, key=lambda row: row["category_id"]
                    ),
                },
                {
                    "currency": "ZZZ",
                    "transaction_count": "1",
                    "inflows": "0.3000",
                    "outflows": "0.0000",
                    "net": "0.3000",
                    "categories": [
                        category(
                            shared,
                            "Renamed shared category",
                            "both",
                            "0.3000",
                            "0.0000",
                            "0.3000",
                            active=False,
                        )
                    ],
                },
            ],
        }
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_report_empty_exact_fraction_and_large_aggregates(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    ensure(
        report(setup)
        == {"month": "2026-09", "transaction_count": "0", "currencies": []}
    )
    key = setup.categories["a"][0]
    for amount in ("0.1000", "0.2000"):
        seed(
            setup, currency="EUR", amount=Decimal(amount), allocations=((key, amount),)
        )
    for _ in range(2):
        seed(
            setup,
            amount=Decimal("999999999999999.9999"),
            allocations=((key, "999999999999999.9999"),),
        )
    with localcontext() as ambient:
        ambient.prec = 2
        ambient.traps[Inexact] = True
        ambient.traps[Rounded] = True
        body = report(setup)
    ensure(body["transaction_count"] == "4")
    ensure([row["currency"] for row in body["currencies"]] == ["EUR", "USD"])
    eur, usd = body["currencies"]
    ensure(eur["outflows"] == "0.3000" and eur["net"] == "-0.3000")
    ensure(usd["outflows"] == "1999999999999999.9998")
    ensure(usd["net"] == "-1999999999999999.9998")
    ensure(usd["categories"][0]["outflows"] == "1999999999999999.9998")


@pytest.mark.parametrize(
    ("direction", "kind"),
    [
        ("outflow", "purchase"),
        ("inflow", "income"),
        ("inflow", "refund"),
        ("inflow", "reimbursement"),
        ("inflow", "adjustment"),
        ("outflow", "adjustment"),
        ("inflow", "transfer"),
        ("outflow", "transfer"),
    ],
)
@pytest.mark.parametrize("status", ["confirmed", "voided"])
@private_transaction_failures
def test_report_kind_status_membership(
    transaction_api_setup: AggregateSetup, direction: str, kind: str, status: str
) -> None:
    setup = transaction_api_setup
    included = status == "confirmed" and kind != "transfer"
    key = setup.categories["a"][0]
    seed(
        setup,
        direction=direction,
        transaction_kind=kind,
        status=status,
        amount=Decimal("0.1250"),
        allocations=((key, "0.1250"),) if included else (),
    )
    body = report(setup)
    if not included:
        ensure(body == {"month": "2026-09", "transaction_count": "0", "currencies": []})
        return
    ensure(body["transaction_count"] == "1" and len(body["currencies"]) == 1)
    currency = body["currencies"][0]
    ensure(currency["transaction_count"] == "1")
    ensure(currency["inflows"] == ("0.1250" if direction == "inflow" else "0.0000"))
    ensure(currency["outflows"] == ("0.1250" if direction == "outflow" else "0.0000"))
    ensure(currency["net"] == ("0.1250" if direction == "inflow" else "-0.1250"))


@private_transaction_failures
def test_refund_and_reimbursement_use_received_month(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    key = setup.categories["a"][0]
    for day, direction, kind, amount in (
        (date(2026, 8, 31), "outflow", "purchase", "100"),
        (date(2026, 9, 1), "inflow", "refund", "25"),
        (date(2026, 10, 1), "inflow", "reimbursement", "50"),
    ):
        seed(
            setup,
            occurred_on=day,
            direction=direction,
            transaction_kind=kind,
            amount=Decimal(amount),
            allocations=((key, amount),),
        )
    for month, inflows, outflows, net in (
        ("2026-08", "0.0000", "100.0000", "-100.0000"),
        ("2026-09", "25.0000", "0.0000", "25.0000"),
        ("2026-10", "50.0000", "0.0000", "50.0000"),
    ):
        body = report(setup, month)
        ensure(body["month"] == month and body["transaction_count"] == "1")
        currency = body["currencies"][0]
        ensure(currency["inflows"] == inflows and currency["outflows"] == outflows)
        ensure(currency["net"] == net)


@pytest.mark.parametrize("case", ["missing", "short", "offsetting", "zero_with_child"])
@private_transaction_failures
def test_inconsistent_parent_fails_whole_report(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    contracts = import_module("app.reports.contracts")
    key = setup.categories["a"][0]
    seed(setup, currency="EUR", amount=Decimal("3"), allocations=((key, "3"),))
    if case == "missing":
        seed(setup, amount=Decimal("2"))
    elif case == "short":
        seed(setup, amount=Decimal("2"), allocations=((key, "1"),))
    elif case == "offsetting":
        seed(setup, amount=Decimal("2"), allocations=((key, "1"),))
        seed(setup, amount=Decimal("2"), allocations=((key, "3"),))
    else:
        seed(setup, amount=Decimal("0"), allocations=((key, "1"),))
    before = snapshot_aggregate_database(setup.engine)
    with pytest.raises(contracts.ReportStateConflict):
        report(setup)
    ensure(snapshot_aggregate_database(setup.engine) == before)


@pytest.mark.parametrize("case", ["name", "scope", "inactive"])
@private_transaction_failures
def test_incompatible_protected_fallback_fails_whole_report(
    transaction_api_setup: AggregateSetup, case: str
) -> None:
    setup = transaction_api_setup
    contracts = import_module("app.reports.contracts")
    fallback = setup.categories["a"][3]
    seed(setup, amount=Decimal("1"), allocations=((fallback, "1"),))
    changes_by_case: dict[str, dict[str, str | bool]] = {
        "name": {"name": "Changed protected label"},
        "scope": {"direction_scope": "outflow"},
        "inactive": {"is_active": False},
    }
    changes = changes_by_case[case]
    with setup.engine.begin() as connection:
        connection.execute(
            update(Category)
            .where(
                Category.ledger_id == setup.pair.a.ledger_id, Category.id == fallback
            )
            .values(**changes)
        )
    with pytest.raises(contracts.ReportStateConflict):
        report(setup)


@pytest.mark.parametrize(
    ("month", "first", "last", "outside"),
    [
        ("0001-01", date(1, 1, 1), date(1, 1, 31), date(1, 2, 1)),
        ("2024-02", date(2024, 2, 1), date(2024, 2, 29), date(2024, 3, 1)),
        ("2026-02", date(2026, 2, 1), date(2026, 2, 28), date(2026, 3, 1)),
        ("9999-12", date(9999, 12, 1), date(9999, 12, 31), date(9999, 11, 30)),
    ],
)
@private_transaction_failures
def test_report_uses_inclusive_business_dates(
    transaction_api_setup: AggregateSetup,
    month: str,
    first: date,
    last: date,
    outside: date,
) -> None:
    setup = transaction_api_setup
    for day in (first, last):
        setup.commit_parent(
            amount=Decimal("0"),
            occurred_on=day,
            occurred_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
    setup.commit_parent(
        occurred_on=outside, occurred_at=datetime(2026, 2, 1, tzinfo=UTC)
    )
    before = report(setup, month)
    ensure(
        before
        == {
            "month": month,
            "transaction_count": "2",
            "currencies": [
                {
                    "currency": "USD",
                    "transaction_count": "2",
                    "inflows": "0.0000",
                    "outflows": "0.0000",
                    "net": "0.0000",
                    "categories": [],
                }
            ],
        }
    )
    with setup.engine.begin() as connection:
        connection.execute(
            update(Ledger)
            .where(Ledger.id == setup.pair.a.ledger_id)
            .values(timezone="Pacific/Kiritimati")
        )
    ensure(report(setup, month) == before)


@private_transaction_failures
def test_report_snapshot_and_bounds(transaction_api_setup: AggregateSetup) -> None:
    setup = transaction_api_setup
    service = import_module("app.reports.service")
    shared = setup.categories["a"][0]
    seed(setup, amount=Decimal("1"), allocations=((shared, "1"),))
    access = setup.access()
    loaded, resume = Event(), Event()
    reader: list[int] = []
    settings_ok: list[bool] = []
    roots: set[tuple[int, int]] = set()

    def selected(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if not reader or get_ident() != reader[0]:
            return
        if not re.search(
            r"\b(?:transactions|transaction_allocations|categories)\b", statement
        ):
            return
        if not statement.lstrip().upper().startswith(("SELECT", "WITH")):
            return
        actual = connection.exec_driver_sql(
            "SELECT current_setting('transaction_isolation'), "
            "current_setting('transaction_read_only'), current_setting('TimeZone'), "
            "current_setting('lock_timeout'), current_setting('statement_timeout')"
        ).one()
        settings_ok.append(
            tuple(actual) == ("repeatable read", "on", "UTC", "5s", "10s")
        )
        roots.add((id(connection), id(connection.get_transaction())))
        if not loaded.is_set():
            loaded.set()
            if not resume.wait(5):
                raise RuntimeError("Synthetic report snapshot gate timed out")

    def read() -> MonthlyReport:
        reader.append(get_ident())
        with Session(setup.engine) as session:
            result = service.get_monthly_report(
                access=access, session=session, month="2026-09"
            )
            ensure(not session.in_transaction())
            return cast(MonthlyReport, result)

    event.listen(setup.engine, "after_cursor_execute", selected)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(read)
            try:
                ensure(loaded.wait(4) and not future.done())
                with setup.engine.begin() as connection:
                    connection.execute(
                        update(Category)
                        .where(
                            Category.ledger_id == access.ledger_id,
                            Category.id == shared,
                        )
                        .values(name="Concurrent renamed category", is_active=False)
                    )
            finally:
                resume.set()
            old = (future.result(timeout=15)).model_dump(mode="json")
    finally:
        event.remove(setup.engine, "after_cursor_execute", selected)
    ensure(bool(settings_ok) and all(settings_ok) and len(roots) == 1)
    ensure(
        old["currencies"][0]["categories"]
        == [
            category(
                shared,
                "Private shared category",
                "both",
                "0.0000",
                "1.0000",
                "-1.0000",
            )
        ]
    )
    ensure(
        report(setup)["currencies"][0]["categories"]
        == [
            category(
                shared,
                "Concurrent renamed category",
                "both",
                "0.0000",
                "1.0000",
                "-1.0000",
                active=False,
            )
        ]
    )


@private_transaction_failures
def test_report_scoped_sql_and_constant_query_count(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    service = import_module("app.reports.service")
    access = setup.access()
    key = setup.categories["a"][0]
    seed(setup, amount=Decimal("1"), allocations=((key, "1"),))
    # A foreign inconsistent parent catches unscoped validation as well as totals.
    seed(setup, actor="b", amount=Decimal("987"))
    counts: list[int] = []
    scoped: list[bool] = []
    orphan_checks: list[bool] = []
    grouped: list[bool] = []

    def selected(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        sql = " ".join(statement.lower().split())
        if not sql.startswith(("select", "with")) or not re.search(
            r"\b(?:transactions|transaction_allocations|categories)\b", sql
        ):
            return
        counts[-1] += 1
        values = (
            tuple(parameters.values())
            if isinstance(parameters, dict)
            else tuple(parameters)
        )
        scoped.append(access.ledger_id in values)
        for table in ("transactions", "transaction_allocations", "categories"):
            for source in re.finditer(rf"\b(?:from|join) {table}\b(?: as (\w+))?", sql):
                qualifier = source.group(1) or table
                scoped.append(
                    bool(
                        re.search(
                            rf"\b{qualifier}\.ledger_id\s*="
                            rf"|=\s*{qualifier}\.ledger_id\b",
                            sql,
                        )
                    )
                )
        # Current FKs forbid orphan setup; inspect the real defensive query instead.
        if "transaction_allocations" in sql and "categories" in sql:
            orphan_checks.append(
                (
                    bool(re.search(r"left (?:outer )?join categories\b", sql))
                    or "not exists" in sql
                )
                and (" is null" in sql or "not exists" in sql)
            )
        grouped.append(any(word in sql for word in ("sum(", "count(", "exists")))
        ensure("for update" not in sql and "for share" not in sql)
        ensure(
            not any(
                f"transactions.{field}" in sql
                for field in ("notes", "merchant_display_name")
            )
        )

    event.listen(setup.engine, "after_cursor_execute", selected)
    try:
        for size in (1, 31):
            if size == 31:
                for _ in range(30):
                    seed(setup, amount=Decimal("1"), allocations=((key, "1"),))
            counts.append(0)
            with Session(setup.engine) as session:
                body = (
                    service.get_monthly_report(
                        access=access, session=session, month="2026-09"
                    )
                ).model_dump(mode="json")
            ensure(body["transaction_count"] == str(size))
            ensure(
                body["currencies"][0]["outflows"]
                == ("1.0000" if size == 1 else "31.0000")
            )
    finally:
        event.remove(setup.engine, "after_cursor_execute", selected)
    ensure(0 < counts[0] == counts[1])
    ensure(bool(scoped) and all(scoped))
    ensure(bool(orphan_checks) and any(orphan_checks))
    ensure(bool(grouped) and all(grouped))


@private_transaction_failures
def test_report_service_revalidates_month(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    contracts = import_module("app.reports.contracts")
    service = import_module("app.reports.service")
    access = setup.access()
    before = snapshot_aggregate_database(setup.engine)
    with (
        Session(setup.engine) as session,
        pytest.raises(contracts.InvalidReportRequest),
    ):
        service.get_monthly_report(access=access, session=session, month="2026-13")
    ensure(snapshot_aggregate_database(setup.engine) == before)
