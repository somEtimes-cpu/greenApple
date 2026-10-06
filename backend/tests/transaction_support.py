"""Transaction-local private assertions; no product/runtime responsibilities."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any

from sqlalchemy import Engine, select

from app.models import Transaction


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


@dataclass(frozen=True, repr=False)
class TransactionSnapshot:
    rows: list[Any]

    def __repr__(self) -> str:
        return "<private complete transaction snapshot>"


def snapshot_transactions(engine: Engine) -> TransactionSnapshot:
    with engine.connect() as connection:
        return TransactionSnapshot(
            list(connection.execute(select(Transaction).order_by(Transaction.id)))
        )


def unchanged(engine: Engine, before: TransactionSnapshot) -> None:
    ensure(snapshot_transactions(engine) == before)
