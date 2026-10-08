"""Mandatory real financial browser runner; intentionally outside test_ discovery."""

import os

import pytest
from frontend_transaction_support import financial_setup
from transaction_support import private_transaction_failures

pytest_plugins = ["transaction_support", "transaction_api_support"]

if not os.environ.get("PEI_TEST_DATABASE_URL"):
    raise RuntimeError("Financial browser acceptance requires a guarded test database")


@private_transaction_failures
def test_real_financial_browser_acceptance(request: pytest.FixtureRequest) -> None:
    with financial_setup(request) as setup:
        setup.prepare_projects()
        setup.run_browser()
