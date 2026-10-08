from importlib import import_module, util

import pytest
from transaction_api_support import AggregateSetup
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]


@pytest.mark.parametrize("trace", ["long", "full"])
@pytest.mark.parametrize(
    "case",
    [
        "input",
        "auth",
        "parent",
        "child",
        "total",
        "state",
        "list",
        "detail",
        "primitive",
        "audit",
        "commit",
        "witness",
        "cursor",
        "setup",
        "teardown",
        "passing",
    ],
)
@private_transaction_failures
def test_native_transaction_api_artifacts_are_private(
    transaction_api_setup: AggregateSetup,
    case: str,
    trace: str,
) -> None:
    ensure(util.find_spec("transaction_api_privacy_control") is not None)
    outcome = import_module("transaction_api_privacy_control").run_control(
        transaction_api_setup, case, trace
    )
    if outcome != "private":
        print("Native aggregate privacy outcome:", outcome)
    ensure(outcome == "private")
