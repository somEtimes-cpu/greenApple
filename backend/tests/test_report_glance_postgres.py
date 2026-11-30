"""Phone glance report: ledger-local periods, exact money and tenant isolation."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session
from tenant_support import assert_same_private_not_found, auth_headers
from test_monthly_report_service_postgres import seed
from transaction_api_support import AggregateSetup, snapshot_aggregate_database

from app.models import Ledger
from app.reports.contracts import ReportStateConflict
from app.reports.range_service import get_glance_report

pytest_plugins = ["transaction_support", "transaction_api_support"]

# 04:00 UTC on 1 December is still Monday 30 November in Chicago.
NOW = datetime(2026, 12, 1, 4, 0, tzinfo=UTC)


def spend(
    setup: AggregateSetup,
    amount: str,
    day: date,
    *,
    category: int = 0,
    actor: str = "a",
    **changes: Any,
) -> UUID:
    return seed(
        setup,
        amount=Decimal(amount),
        occurred_on=day,
        actor=actor,
        allocations=((setup.categories[actor][category], amount),),
        **changes,
    )


def set_ledger(setup: AggregateSetup, **values: str) -> None:
    with setup.engine.begin() as connection:
        connection.execute(
            update(Ledger).where(Ledger.id == setup.pair.a.ledger_id).values(**values)
        )


def glance(setup: AggregateSetup, now: datetime = NOW) -> dict[str, Any]:
    with Session(setup.engine) as session:
        result = get_glance_report(access=setup.access(), session=session, now=now)
        assert not session.in_transaction()
        return result.model_dump(mode="json")


def test_glance_periods_precision_unclassified_and_transfers(
    transaction_api_setup: AggregateSetup,
) -> None:
    s = transaction_api_setup
    set_ledger(s, timezone="America/Chicago")
    shared, _, inflow, unclassified = s.categories["a"]
    spend(s, "0.0001", date(2026, 11, 30))
    spend(s, "2.5000", date(2026, 12, 3))  # Later this week, next month.
    spend(s, "10.1234", date(2026, 11, 2), category=3)
    spend(
        s,
        "5",
        date(2026, 11, 10),
        category=2,
        direction="inflow",
        transaction_kind="income",
    )
    seed(
        s,
        amount=Decimal(80),
        occurred_on=date(2026, 11, 30),
        transaction_kind="transfer",
    )
    seed(
        s,
        amount=Decimal(40),
        occurred_on=date(2026, 11, 30),
        direction="inflow",
        transaction_kind="transfer",
    )
    spend(s, "999", date(2026, 11, 30), status="voided")
    spend(s, "20", date(2026, 10, 15))
    spend(s, "7", date(2026, 11, 5), currency="EUR")
    spend(s, "987", date(2026, 11, 30), actor="b")
    before = snapshot_aggregate_database(s.engine)
    body = glance(s)
    assert snapshot_aggregate_database(s.engine) == before
    assert {key: body[key] for key in body if key != "currencies"} == {
        "today": "2026-11-30",
        "week_from": "2026-11-30",
        "week_to": "2026-12-06",
        "month": "2026-11",
        "month_from": "2026-11-01",
        "month_to": "2026-11-30",
        "previous_month": "2026-10",
    }
    usd, eur = body["currencies"]
    shared_spend = {
        "category_id": str(shared),
        "name": "Private shared category",
        "is_unclassified": False,
    }
    assert usd == {
        "currency": "USD",
        "today": {
            "outflows": "0.0001",
            "top_categories": [{**shared_spend, "outflows": "0.0001"}],
        },
        # The week runs into December, so it has its own categories.
        "week": {
            "outflows": "2.5001",
            "top_categories": [{**shared_spend, "outflows": "2.5001"}],
        },
        "month": {
            "outflows": "10.1235",
            "top_categories": [
                {
                    "category_id": str(unclassified),
                    "name": "Unclassified",
                    "is_unclassified": True,
                    "outflows": "10.1234",
                },
                {**shared_spend, "outflows": "0.0001"},
            ],
            "inflows": "5.0000",
            "net": "-5.1235",
            "previous_outflows": "20.0000",
            "change": "-9.8765",
        },
    }
    assert (eur["currency"], eur["month"]["outflows"], eur["month"]["change"]) == (
        "EUR",
        "7.0000",
        "7.0000",
    )
    assert eur["today"] == {"outflows": "0.0000", "top_categories": []}
    assert inflow not in {
        UUID(c["category_id"]) for c in usd["month"]["top_categories"]
    }

    # In UTC the same instant is already 1 December: a new month, the same week.
    set_ledger(s, timezone="UTC")
    utc = glance(s)
    assert (utc["today"], utc["month"], utc["previous_month"]) == (
        "2026-12-01",
        "2026-12",
        "2026-11",
    )
    usd = utc["currencies"][0]
    assert (usd["week"]["outflows"], usd["today"]["outflows"]) == ("2.5001", "0.0000")
    assert (usd["month"]["outflows"], usd["month"]["change"]) == ("2.5000", "-7.6235")
    assert usd["month"]["top_categories"] == [{**shared_spend, "outflows": "2.5000"}]


def test_glance_base_currency_first_zero_filled_and_year_boundary(
    transaction_api_setup: AggregateSetup,
) -> None:
    s = transaction_api_setup
    set_ledger(s, base_currency="GBP")
    spend(s, "3", date(2025, 12, 31))
    body = glance(s, datetime(2026, 1, 1, 12, tzinfo=UTC))
    assert (body["month"], body["previous_month"], body["week_from"]) == (
        "2026-01",
        "2025-12",
        "2025-12-29",
    )
    gbp, usd = body["currencies"]
    empty = {"outflows": "0.0000", "top_categories": []}
    assert gbp == {
        "currency": "GBP",
        "today": empty,
        "week": empty,
        "month": {
            **empty,
            **dict.fromkeys(
                ("inflows", "net", "previous_outflows", "change"), "0.0000"
            ),
        },
    }
    assert (usd["week"]["outflows"], usd["month"]["change"]) == ("3.0000", "-3.0000")
    assert [c["outflows"] for c in usd["week"]["top_categories"]] == ["3.0000"]


def test_glance_top_categories_cap_five_with_name_ties(
    transaction_api_setup: AggregateSetup,
) -> None:
    s = transaction_api_setup
    ledger = s.pair.a.ledger_id
    with s.engine.begin() as connection:
        extra = [
            s.scenario.insert_category(
                connection, ledger_id=ledger, name=name, direction_scope="outflow"
            )
            for name in ("Books", "Coffee", "Dining", "Fuel")
        ]
    for key, amount in zip(
        (*extra, s.categories["a"][0]), ("4", "4", "9", "1", "2"), strict=True
    ):
        seed(
            s,
            amount=Decimal(amount),
            occurred_on=date(2026, 11, 20),
            allocations=((key, amount),),
        )
    spend(s, "6", date(2026, 11, 21), category=3)
    body = glance(s, datetime(2026, 11, 25, tzinfo=UTC))
    usd = body["currencies"][0]
    names = [c["name"] for c in usd["month"]["top_categories"]]
    assert names == [
        "Dining",
        "Unclassified",
        "Books",
        "Coffee",
        "Private shared category",
    ]
    # Wednesday 25 November: the week began on the 23rd, after all of it.
    assert usd["week"] == {"outflows": "0.0000", "top_categories": []}


def test_glance_inconsistent_allocations_fail_closed(
    transaction_api_setup: AggregateSetup,
) -> None:
    s = transaction_api_setup
    seed(s, amount=Decimal(1), occurred_on=date(2026, 11, 3))
    with pytest.raises(ReportStateConflict):
        glance(s)


def test_glance_tenancy_roles_and_validation(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    today = datetime.now(UTC).date()
    spend(setup, "1.2345", today)
    spend(setup, "987", today, actor="b")
    for tenant, other, expected in (
        (setup.pair.a, setup.pair.b, "1.2345"),
        (setup.pair.b, setup.pair.a, "987.0000"),
    ):
        headers = auth_headers(setup.token_for(subject=tenant.subject))
        path = f"/api/v1/ledgers/{tenant.ledger_id}/reports/glance"
        before = snapshot_aggregate_database(setup.engine)
        response = setup.client.get(path, headers=headers)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["currencies"][0]["week"]["outflows"] == expected
        denied = setup.client.get(
            f"/api/v1/ledgers/{other.ledger_id}/reports/glance", headers=headers
        )
        missing = setup.client.get(
            f"/api/v1/ledgers/{uuid4()}/reports/glance", headers=headers
        )
        assert_same_private_not_found(denied, missing)
        assert snapshot_aggregate_database(setup.engine) == before
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    member = auth_headers(setup.token_for(subject=setup.pair.b.subject))
    roles: tuple[Literal["owner", "editor", "viewer"], ...] = (
        "owner",
        "editor",
        "viewer",
    )
    for role in roles:
        setup.scenario.commit_role_change(
            user_id=setup.pair.b.user_id, ledger_id=shared, role=role
        )
        assert (
            setup.client.get(
                f"/api/v1/ledgers/{shared}/reports/glance", headers=member
            ).status_code
            == 200
        )
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.b.user_id, ledger_id=shared
    )
    assert (
        setup.client.get(
            f"/api/v1/ledgers/{shared}/reports/glance", headers=member
        ).status_code
        == 404
    )
    path = f"/api/v1/ledgers/{setup.pair.a.ledger_id}/reports/glance?month=2026-11"
    assert setup.client.get(path).status_code == 401
    assert setup.client.get(path, headers=member).status_code == 404
    response = setup.client.get(
        path, headers=auth_headers(setup.token_for(subject=setup.pair.a.subject))
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
