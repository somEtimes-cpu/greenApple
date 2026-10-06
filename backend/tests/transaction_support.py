"""Transaction-local private assertions; no product/runtime responsibilities."""

from collections.abc import Callable
from functools import wraps


class PrivateTransactionFailure(AssertionError):
    pass


def ensure(condition: bool) -> None:
    if not condition:
        raise PrivateTransactionFailure("Private transaction assertion failed")


def private_transaction_failures[**P](test: Callable[P, None]) -> Callable[P, None]:
    @wraps(test)
    def checked(*args: P.args, **kwargs: P.kwargs) -> None:
        failed = False
        try:
            test(*args, **kwargs)
        except Exception:
            failed = True
        # Work/cleanup frames and their exception have unwound. Inputs at this
        # boundary must themselves be safe case labels or redacted fixtures.
        if failed:
            raise AssertionError("Private transaction assertion failed") from None

    return checked
