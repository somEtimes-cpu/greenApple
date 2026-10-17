"""Real selected-pair route with private authenticated fixture failures."""

from monthly_target_support import TargetSetup, target_path
from tenant_support import auth_headers
from transaction_support import ensure, private_transaction_failures

pytest_plugins = [
    "transaction_support",
    "transaction_api_support",
    "monthly_target_support",
]


@private_transaction_failures
def test_target_route_selected_pair(monthly_target_setup: TargetSetup) -> None:
    setup = monthly_target_setup.base
    response = setup.client.get(
        target_path(setup.pair.a.ledger_id),
        params={"month": "2026-09", "currency": "USD"},
        headers=auth_headers(setup.token_for(subject=setup.pair.a.subject)),
    )
    ensure(response.status_code == 200)
    ensure(response.json() == {"month": "2026-09", "currency": "USD", "target": None})
    ensure(response.headers.get("Cache-Control") == "no-store")
