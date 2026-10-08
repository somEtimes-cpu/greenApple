from importlib import import_module, util

import pytest
from transaction_api_support import AggregateSetup
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]


def test_financial_native_privacy_controls_exist() -> None:
    ensure(util.find_spec("frontend_transaction_privacy_control") is not None)


@pytest.mark.parametrize("trace", ["long", "full"])
@pytest.mark.parametrize(
    "case",
    [
        "setup",
        "validation",
        "operation",
        "commit",
        "observer",
        "cleanup",
        "scanner",
        "interrupt",
        "exit",
        "skip",
        "passing",
    ],
)
@private_transaction_failures
def test_native_financial_failure_reports(
    transaction_api_setup: AggregateSetup, case: str, trace: str
) -> None:
    outcome = import_module("frontend_transaction_privacy_control").run_native_control(
        transaction_api_setup, case, trace
    )
    if outcome != "private":
        print("Financial native privacy classification:", outcome)
    ensure(outcome == "private")


@private_transaction_failures
def test_financial_native_disclosure_is_detected_and_restored(
    transaction_api_setup: AggregateSetup,
) -> None:
    ensure(
        import_module("frontend_transaction_privacy_control").run_native_sensitivity(
            transaction_api_setup
        )
        == "detected_and_restored"
    )


@pytest.mark.parametrize("mode", ["baseline", "artifact", "suppressed"])
@private_transaction_failures
def test_browser_financial_failure_artifacts(mode: str) -> None:
    expected = {
        "baseline": "private",
        "artifact": "artifact_detected",
        "suppressed": "suppression_detected",
    }[mode]
    ensure(
        import_module("frontend_transaction_privacy_control").run_browser_control(mode)
        == expected
    )
    if mode != "baseline":
        ensure(
            import_module("frontend_transaction_privacy_control").run_browser_control(
                "baseline"
            )
            == "private"
        )
