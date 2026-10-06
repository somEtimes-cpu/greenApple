from collections.abc import Callable
from importlib import import_module, util
from typing import cast

import pytest
from test_transaction_schema_postgres import SchemaSetup
from test_transaction_schema_postgres import transaction_setup as _transaction_setup
from transaction_support import private_transaction_failures

transaction_setup = _transaction_setup
pytest_plugins = ["transaction_support"]


@pytest.mark.parametrize(
    "case",
    [
        "matrix",
        "nan",
        "float_guard",
        "scale_guard",
        "global_fk",
        "history_mutant",
        "boundary_mutant",
    ],
)
@private_transaction_failures
def test_transaction_mutants_fail_and_restore(
    transaction_setup: SchemaSetup, case: str
) -> None:
    assert util.find_spec("transaction_privacy_control") is not None, (
        "Native sensitivity control must exist"
    )
    run = cast(
        Callable[[SchemaSetup, str, str], str],
        import_module("transaction_privacy_control").run_control,
    )
    outcome = run(transaction_setup, case, "full")
    if outcome != "detected_and_restored":
        print("Native sensitivity outcome:", outcome)
    assert outcome == "detected_and_restored"
