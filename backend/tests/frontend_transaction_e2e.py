"""Mandatory real financial browser runner; intentionally outside test_ discovery."""

import os

import pytest
from frontend_transaction_support import financial_setup, private_financial_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]

if not os.environ.get("GREENAPPLE_TEST_DATABASE_URL"):
    raise RuntimeError("Financial browser acceptance requires a guarded test database")


@private_financial_failures
def test_real_financial_browser_acceptance(request: pytest.FixtureRequest) -> None:
    with financial_setup(request) as setup:
        setup.prepare_projects()
        setup.run_browser()
