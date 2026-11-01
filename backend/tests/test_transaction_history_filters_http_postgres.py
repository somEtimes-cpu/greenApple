from typing import Literal
from uuid import UUID, uuid4

import pytest
from tenant_support import auth_headers
from test_transaction_api_http import call
from test_transaction_api_writes_postgres import data
from transaction_api_support import AggregateSetup, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
@private_transaction_failures
def test_filtered_history_allows_current_shared_members(
    transaction_api_setup: AggregateSetup, role: Literal["owner", "editor", "viewer"]
) -> None:
    setup = transaction_api_setup
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    response = call(
        setup,
        "POST",
        ledger_id=shared,
        json=data(
            setup,
            "shared",
            allocations=[
                {"category_id": setup.categories["shared"][0], "amount": "7"},
                {"category_id": setup.categories["shared"][1], "amount": "5"},
            ],
        ).model_dump(mode="json"),
    )
    ensure(response.status_code == 201)
    key = UUID(response.json()["id"])
    setup.scenario.commit_role_change(
        user_id=setup.pair.b.user_id, ledger_id=shared, role=role
    )
    before = snapshot_aggregate_database(setup.engine)
    response = call(
        setup,
        actor="b",
        ledger_id=shared,
        params={
            "date_from": "2026-01-02",
            "date_to": "2026-01-02",
            "direction": "outflow",
            "category_id": str(setup.categories["shared"][1]),
            "status": "all",
            "limit": "50",
            "merchant_q": "merchant sentinel",
            "amount_min": "12",
            "amount_max": "12",
            "has_evidence": "false",
            "reimbursement": "none",
            "refund_linked": "false",
        },
    )
    ensure(response.status_code == 200)
    ensure(
        [row["id"] for row in response.json()["transactions"]] == [str(key)]
        and response.json()["transactions"][0]["amount"] == "12.0000"
        and response.headers["Cache-Control"] == "no-store"
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_filtered_owner_history_keeps_ledger_and_category_authority_private(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    response = call(setup, "POST", json=data(setup).model_dump(mode="json"))
    ensure(response.status_code == 201)
    own = response.json()["id"]
    response = call(
        setup, "POST", actor="b", json=data(setup, "b").model_dump(mode="json")
    )
    ensure(response.status_code == 201)
    filters = {
        "date_from": "2026-01-02",
        "date_to": "2026-01-02",
        "direction": "outflow",
        "category_id": str(setup.categories["a"][0]),
    }
    before = snapshot_aggregate_database(setup.engine)
    response = call(setup, params=filters)
    ensure(
        response.status_code == 200
        and [row["id"] for row in response.json()["transactions"]] == [own]
    )
    denied = call(setup, actor="b", ledger_id=setup.pair.a.ledger_id, params=filters)
    ensure(
        denied.status_code == 404
        and denied.json()
        == {"error": {"code": "not_found", "message": "Not found.", "details": {}}}
    )
    missing = call(setup, actor="b", ledger_id=uuid4(), params=filters)
    ensure(missing.status_code == 404 and missing.content == denied.content)
    results = [
        call(setup, params={**filters, "category_id": str(category)})
        for category in (setup.categories["b"][0], uuid4())
    ]
    ensure(
        all(result.status_code == 200 for result in results)
        and results[0].json()
        == results[1].json()
        == {"transactions": [], "next_cursor": None}
    )
    ensure(snapshot_aggregate_database(setup.engine) == before)


@private_transaction_failures
def test_removed_member_cannot_replay_filtered_history_or_its_cursor(
    transaction_api_setup: AggregateSetup,
) -> None:
    setup = transaction_api_setup
    shared = setup.pair.shared_ledger_id
    assert shared is not None
    for _ in range(2):
        response = call(
            setup,
            "POST",
            ledger_id=shared,
            json=data(setup, "shared").model_dump(mode="json"),
        )
        ensure(response.status_code == 201)
    headers = auth_headers(setup.token_for(subject=setup.pair.b.subject))
    filters = {
        "date_from": "2026-01-02",
        "date_to": "2026-01-02",
        "direction": "outflow",
        "category_id": str(setup.categories["shared"][0]),
        "limit": "1",
    }
    response = call(setup, actor="b", ledger_id=shared, headers=headers, params=filters)
    ensure(response.status_code == 200)
    cursor = response.json()["next_cursor"]
    ensure(isinstance(cursor, str) and bool(cursor))
    setup.scenario.commit_membership_removal(
        user_id=setup.pair.b.user_id, ledger_id=shared
    )
    before = snapshot_aggregate_database(setup.engine)
    for params in (filters, {**filters, "cursor": cursor}):
        denied = call(
            setup, actor="b", ledger_id=shared, headers=headers, params=params
        )
        ensure(
            denied.status_code == 404
            and denied.json()
            == {
                "error": {
                    "code": "not_found",
                    "message": "Not found.",
                    "details": {},
                }
            }
            and denied.headers["Cache-Control"] == "no-store"
        )
    ensure(snapshot_aggregate_database(setup.engine) == before)
