"""Resource-local exact ownership and payload-free failure boundaries."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import wraps
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, delete, insert, select
from tenant_support import TenantScenario

from app.models import Category, Ledger, LedgerMembership, PaymentMethod, User


class PrivateFailure(AssertionError):
    pass


def private_failures[**P](test: Callable[P, None]) -> Callable[P, None]:
    @wraps(test)
    def checked(*args: P.args, **kwargs: P.kwargs) -> None:
        failed = False
        try:
            test(*args, **kwargs)
        except PrivateFailure:
            failed = True
        if failed:
            raise AssertionError("Private payment assertion failed") from None

    return checked


def ensure(condition: bool) -> None:
    if not condition:
        raise PrivateFailure("Private payment assertion failed")


@dataclass(frozen=True, slots=True, repr=False)
class PrivateSnapshot:
    rows: list[Any]

    def __repr__(self) -> str:
        return "<private payment snapshot>"


def snapshot(engine: Engine) -> PrivateSnapshot:
    with engine.connect() as connection:
        return PrivateSnapshot(
            [
                list(
                    connection.execute(
                        select(model).order_by(*model.__table__.primary_key)
                    )
                )
                for model in (User, Ledger, LedgerMembership, Category, PaymentMethod)
            ]
        )


def unchanged(engine: Engine, before: PrivateSnapshot) -> None:
    ensure(snapshot(engine) == before)


@dataclass(repr=False)
class Methods:
    scenario: TenantScenario
    _ids: list[UUID] = field(default_factory=list)

    def __repr__(self) -> str:
        return "<owned payment setup>"

    def commit_method(self, *, ledger_id: UUID, **metadata: Any) -> UUID:
        if ledger_id not in self.scenario._ledgers:
            raise ValueError("Payment setup requires an owned ledger")
        key = uuid4()
        with self.scenario.engine.begin() as connection:
            connection.execute(
                insert(PaymentMethod).values(id=key, ledger_id=ledger_id, **metadata)
            )
        self._ids.append(key)
        return key

    def cleanup(self) -> None:
        with self.scenario.engine.begin() as connection:
            connection.execute(
                delete(PaymentMethod).where(PaymentMethod.id.in_(self._ids))
            )


@contextmanager
def methods(scenario: TenantScenario) -> Iterator[Methods]:
    owned = Methods(scenario)
    try:
        yield owned
    finally:
        owned.cleanup()
