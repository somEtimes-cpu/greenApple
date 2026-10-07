from importlib import import_module, util

import pytest
from allocation_support import AllocationSetup
from allocation_support import allocation_setup as _allocation_setup
from transaction_support import ensure, private_transaction_failures

allocation_setup = _allocation_setup
pytest_plugins = ["transaction_support", "allocation_support"]


@pytest.mark.parametrize(
    "case",
    [
        "transaction_fk",
        "category_fk",
        "unique",
        "zero",
        "nan",
        "float_bind",
        "scale_bind",
        "float_confidence",
        "scale_confidence",
        "sum",
        "prelock",
        "order",
        "share",
        "inactive",
        "scope",
        "fallback",
        "remainder",
        "parent_scope",
        "category_scope",
        "commit",
        "boundary",
        "owner_catches",
    ],
)
@private_transaction_failures
def test_allocation_mutants_fail_and_restore(
    allocation_setup: AllocationSetup, case: str
) -> None:
    ensure(util.find_spec("allocation_privacy_control") is not None)
    outcome = import_module("allocation_privacy_control").run_control(
        allocation_setup, case, "full"
    )
    if outcome != "detected_and_restored":
        print("Native allocation sensitivity outcome:", outcome)
    ensure(outcome == "detected_and_restored")
