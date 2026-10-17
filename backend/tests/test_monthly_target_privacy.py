"""Only fixed classifications escape the disposable target privacy runs."""

from importlib import import_module

import pytest
from monthly_target_support import TargetSetup
from transaction_support import ensure, private_transaction_failures

pytest_plugins = [
    "transaction_support",
    "transaction_api_support",
    "monthly_target_support",
]


@pytest.mark.parametrize("trace", ["long", "full"])
@pytest.mark.parametrize(
    "case",
    [
        "setup",
        "input",
        "auth",
        "row",
        "audit",
        "commit",
        "witness",
        "teardown",
        "passing",
    ],
)
@private_transaction_failures
def test_target_native_failure_privacy(
    monthly_target_setup: TargetSetup, case: str, trace: str
) -> None:
    outcome = import_module("monthly_target_privacy_control").run_control(
        monthly_target_setup, case, trace
    )
    if outcome != "private":
        print("Native target privacy outcome:", outcome)
    ensure(outcome == "private")
