from collections.abc import Callable
from importlib import import_module, util
from typing import cast

import pytest
from test_transaction_schema_postgres import SchemaSetup
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import private_transaction_failures

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@pytest.mark.parametrize("trace", ["long", "full"])
@pytest.mark.parametrize(
    "case",
    [
        "unit",
        "unit_failure",
        "round_trip",
        "binding",
        "sql",
        "history",
        "api",
        "passing",
    ],
)
@private_transaction_failures
def test_actual_transaction_callers_keep_reports_private(
    transaction_setup: SchemaSetup, case: str, trace: str
) -> None:
    assert util.find_spec("transaction_privacy_control") is not None, (
        "Native privacy control must exist"
    )
    run = cast(
        Callable[[SchemaSetup, str, str], str],
        import_module("transaction_privacy_control").run_control,
    )
    outcome = run(transaction_setup, case, trace)
    if outcome != "private":
        print("Native privacy outcome:", outcome)
    assert outcome == "private"
