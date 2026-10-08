from importlib import import_module, util

import pytest
from transaction_api_support import AggregateSetup
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]


@pytest.mark.parametrize(
    "case",
    [
        "list_scope",
        "item_scope",
        "payment_scope",
        "category_scope",
        "route_role",
        "service_role",
        "client_actor",
        "detail_isolation",
        "payment_share",
        "payment_active",
        "skip_primitive",
        "catch_allocation",
        "presence_change",
        "ignore_allocation_change",
        "skip_audit",
        "split_audit",
        "catch_audit",
        "wrong_actor",
        "copy_metadata",
        "repeat_void",
        "edit_void",
        "correlation_dedupe",
        "correlation_ownership",
        "premature_response",
        "stream_cap",
        "money_numeric",
        "money_scale",
        "receipt_ownership",
        "precommit_ownership",
        "work_boundary",
        "fixture_boundary",
        "scanner_boundary",
    ],
)
@private_transaction_failures
def test_actual_transaction_api_defects_are_detected_and_restored(
    transaction_api_setup: AggregateSetup,
    case: str,
) -> None:
    ensure(util.find_spec("transaction_api_privacy_control") is not None)
    outcome = import_module("transaction_api_privacy_control").run_control(
        transaction_api_setup, case, "full"
    )
    if outcome != "detected_and_restored":
        print("Native aggregate sensitivity outcome:", outcome)
    ensure(outcome == "detected_and_restored")
