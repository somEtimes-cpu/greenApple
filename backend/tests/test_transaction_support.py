import importlib
import importlib.util
import traceback

import pytest


def test_private_failure_unwinds_work_frame() -> None:
    assert importlib.util.find_spec("transaction_support") is not None, (
        "Private transaction boundary must exist"
    )
    support = importlib.import_module("transaction_support")
    finished: list[bool] = []

    @support.private_transaction_failures
    def work() -> None:
        try:
            support.ensure(False)
        finally:
            finished.append(True)

    with pytest.raises(AssertionError) as caught:
        work()
    assert finished == [True]
    assert str(caught.value) == "Private transaction assertion failed"
    assert all(frame.name != "work" for frame in traceback.extract_tb(caught.tb))
    assert caught.value.__context__ is None


@pytest.mark.parametrize("case", ["unexpected", "success", "cancellation"])
def test_boundary_preserves_failure_and_cancellation(case: str) -> None:
    assert importlib.util.find_spec("transaction_support") is not None
    support = importlib.import_module("transaction_support")

    @support.private_transaction_failures
    def work() -> None:
        if case == "unexpected":
            raise ValueError("Synthetic private diagnostic")
        if case == "cancellation":
            raise KeyboardInterrupt

    if case == "unexpected":
        with pytest.raises(
            AssertionError, match="^Private transaction assertion failed$"
        ):
            work()
    elif case == "cancellation":
        with pytest.raises(KeyboardInterrupt):
            work()
    else:
        work()
