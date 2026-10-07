from importlib import import_module, util

import pytest
from allocation_support import AllocationSetup
from allocation_support import allocation_setup as _allocation_setup
from transaction_support import ensure, private_transaction_failures

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


@pytest.mark.parametrize("trace", ["long", "full"])
@pytest.mark.parametrize(
    "case",
    [
        "input",
        "binding",
        "sql",
        "primitive",
        "rollback",
        "history",
        "migration",
        "passing",
    ],
)
@private_transaction_failures
def test_actual_allocation_callers_keep_reports_private(
    allocation_setup: AllocationSetup, case: str, trace: str
) -> None:
    ensure(util.find_spec("allocation_privacy_control") is not None)
    outcome = import_module("allocation_privacy_control").run_control(
        allocation_setup, case, trace
    )
    if outcome != "private":
        print("Native allocation privacy outcome:", outcome)
    ensure(outcome == "private")
