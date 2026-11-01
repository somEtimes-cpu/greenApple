"""Transaction-local private assertions; no product/runtime responsibilities.

PYTEST_DONT_REWRITE: payload-free boolean assertions intentionally avoid introspection.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from typing import Any
from uuid import UUID, uuid4

import pytest
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed
from sqlalchemy import Connection, Engine, MetaData, Row, Table, delete, insert, select
from tenant_support import TenantScenario

from app.models import (
    Category,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionDirection,
    TransactionKind,
    TransactionStatus,
    User,
)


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
        except (Exception, Failed):
            failed = True
        # Work/cleanup frames and their exception have unwound. Inputs at this
        # boundary must themselves be safe case labels or redacted fixtures.
        if failed:
            # Pytest keeps separate fixture and failure-report capture buffers.
            for handler in logging.getLogger().handlers:
                if isinstance(handler, LogCaptureHandler):
                    handler.clear()
            raise AssertionError("Private transaction assertion failed") from None

    setattr(checked, "_private_transaction_test", True)
    return checked


class PrivateFixtureArguments(dict[str, Any]):
    def __repr__(self) -> str:
        return "<private transaction fixture arguments>"


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> Iterator[None]:
    # Full tracebacks include pytest's transitive fixture dictionary, not just
    # the function's explicit arguments. Keep its exact contents/lookup behavior
    # but never render private Engine URLs or other predecessor fixture values.
    if getattr(pyfuncitem.obj, "_private_transaction_test", False):
        pyfuncitem.funcargs = PrivateFixtureArguments(pyfuncitem.funcargs)
    yield


@dataclass(frozen=True, repr=False)
class TransactionSnapshot:
    rows: list[Any]

    def __repr__(self) -> str:
        return "<private complete transaction snapshot>"


def table_snapshot_rows(connection: Connection, name: str) -> list[Row[Any]]:
    # Observe the revision's actual columns, including later MFA/provenance fields.
    table = Table(name, MetaData(), autoload_with=connection, resolve_fks=False)
    return list(connection.execute(select(table).order_by(*table.primary_key)))


def snapshot_transactions(engine: Engine) -> TransactionSnapshot:
    with engine.connect() as connection:
        return TransactionSnapshot(table_snapshot_rows(connection, "transactions"))


def unchanged(engine: Engine, before: TransactionSnapshot) -> None:
    ensure(snapshot_transactions(engine) == before)


def snapshot_database(
    engine: Engine, *, include_transactions: bool = True
) -> TransactionSnapshot:
    models = (User, Ledger, LedgerMembership, Category, PaymentMethod)
    with engine.connect() as connection:
        rows = [
            table_snapshot_rows(connection, "users")
            if model is User
            else list(
                connection.execute(select(model).order_by(*model.__table__.primary_key))
            )
            for model in models
        ]
        if include_transactions:
            rows.append(table_snapshot_rows(connection, "transactions"))
        return TransactionSnapshot(rows)


@dataclass(repr=False)
class Transactions:
    scenario: TenantScenario
    _ids: list[UUID] = field(default_factory=list)

    def __repr__(self) -> str:
        return "<exact owned transaction setup>"

    def commit_transaction(
        self,
        *,
        ledger_id: UUID,
        created_by_user_id: UUID,
        direction: TransactionDirection,
        transaction_kind: TransactionKind,
        amount: Decimal,
        currency: str,
        occurred_on: date,
        payment_method_id: UUID | None = None,
        status: TransactionStatus = TransactionStatus.CONFIRMED,
        occurred_at: datetime | None = None,
        merchant_display_name: str | None = None,
        source_name: str | None = None,
        notes: str | None = None,
    ) -> UUID:
        self.scenario._require_setup_finished()
        if (
            ledger_id not in self.scenario._ledgers
            or created_by_user_id not in self.scenario._users
        ):
            raise ValueError("Transaction setup requires owned ledger and creator")
        key = uuid4()
        with self.scenario.engine.begin() as connection:
            connection.execute(
                insert(Transaction).values(
                    id=key,
                    ledger_id=ledger_id,
                    created_by_user_id=created_by_user_id,
                    direction=direction,
                    transaction_kind=transaction_kind,
                    amount=amount,
                    currency=currency,
                    occurred_on=occurred_on,
                    payment_method_id=payment_method_id,
                    status=status,
                    occurred_at=occurred_at,
                    merchant_display_name=merchant_display_name,
                    source_name=source_name,
                    notes=notes,
                )
            )
        self._ids.append(key)
        return key

    def cleanup(self) -> None:
        with self.scenario.engine.begin() as connection:
            connection.execute(delete(Transaction).where(Transaction.id.in_(self._ids)))
        self._ids.clear()


@contextmanager
def transactions(scenario: TenantScenario) -> Iterator[Transactions]:
    owned = Transactions(scenario)
    try:
        yield owned
    finally:
        owned.cleanup()
