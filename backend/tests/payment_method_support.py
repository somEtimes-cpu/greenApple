"""Resource-local exact ownership and payload-free failure boundaries."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from threading import Lock
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, delete, event, insert, select
from tenant_support import TenantScenario

from app.models import Category, Ledger, LedgerMembership, PaymentMethod, User
from app.payment_methods import service as payment_method_service
from app.payment_methods.contracts import PaymentMethodResponse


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


@dataclass(slots=True, repr=False)
class InsertWitness:
    # Only this generated key and counters survive execution inspection.
    key: UUID | None = None
    allocations: int = 0
    inserts: int = 0

    def __repr__(self) -> str:
        return "<redacted payment INSERT witness>"


_operation: ContextVar[InsertWitness | None] = ContextVar(
    "payment_test_operation", default=None
)
_spy_lock = Lock()
_spy_users = 0
_original_allocator: Callable[[], UUID] | None = None


def _allocate() -> UUID:
    assert _original_allocator is not None
    key = _original_allocator()
    witness = _operation.get()
    if witness is not None:
        witness.allocations += 1
        witness.key = key
    return key


@contextmanager
def insert_witness(engine: Engine) -> Iterator[InsertWitness]:
    global _spy_users, _original_allocator
    witness = InsertWitness()
    token = _operation.set(witness)

    def executed(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        # No SQL/parameter repr, retained execution context, or RETURNING access.
        # Inspect the actual bound parameters only during this callback.
        if _operation.get() is not witness or executemany or not context.isinsert:
            return
        compiled = context.compiled
        if (
            compiled is None
            or getattr(getattr(compiled.statement, "table", None), "name", None)
            != "payment_methods"
        ):
            return
        if (
            isinstance(parameters, dict)
            and isinstance(parameters.get("id"), UUID)
            and parameters["id"] == witness.key
        ):
            witness.inserts += 1

    with _spy_lock:
        if _spy_users == 0:
            _original_allocator = getattr(payment_method_service, "uuid4")
            setattr(payment_method_service, "uuid4", _allocate)
        _spy_users += 1
    event.listen(engine, "after_cursor_execute", executed)
    try:
        yield witness
    finally:
        event.remove(engine, "after_cursor_execute", executed)
        _operation.reset(token)
        with _spy_lock:
            _spy_users -= 1
            if _spy_users == 0:
                assert _original_allocator is not None
                setattr(payment_method_service, "uuid4", _original_allocator)
                _original_allocator = None


@dataclass(slots=True, repr=False)
class _Receipt:
    count: int = 0
    key: UUID | None = None
    status: int | None = None

    def __repr__(self) -> str:
        return "<redacted payment receipt>"


@contextmanager
def owned_post(
    owned: Methods,
    client: TestClient,
    ledger: UUID,
    auth: dict[str, str],
    *,
    data: dict[str, object],
) -> Iterator[httpx.Response]:
    if ledger not in owned.scenario._ledgers:
        raise ValueError("Operation requires an owned ledger")
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    marker = object()
    receipt = _Receipt()

    def completed(response: httpx.Response) -> None:
        if response.request.extensions.get("greenapple_payment_creation") is not marker:
            return
        receipt.count += 1
        receipt.status = response.status_code
        if response.status_code != 201:
            return
        response.read()
        try:
            receipt.key = PaymentMethodResponse.model_validate_json(response.content).id
        except (ValidationError, ValueError):
            receipt.key = None

    client.event_hooks["response"].append(completed)
    try:
        with insert_witness(engine) as witness:
            try:
                response = client.post(
                    f"/api/v1/ledgers/{ledger}/payment-methods",
                    headers=auth,
                    json=data,
                    extensions={"greenapple_payment_creation": marker},
                )
                yield response
            finally:
                if receipt.status == 201:
                    ensure(
                        witness.allocations == 1
                        and witness.inserts == 1
                        and receipt.count == 1
                        and witness.key == receipt.key
                    )
                    with owned.scenario.engine.connect() as observer:
                        committed = observer.scalar(
                            select(PaymentMethod.id).where(
                                PaymentMethod.id == receipt.key,
                                PaymentMethod.ledger_id == ledger,
                            )
                        )
                    ensure(committed is not None)
                    assert receipt.key is not None
                    owned._ids.append(receipt.key)
                elif receipt.count != 1 or receipt.status not in {
                    400,
                    401,
                    403,
                    404,
                    409,
                    413,
                    415,
                    422,
                }:
                    ensure(False)  # An uncertain operation grants no cleanup rights.
    finally:
        client.event_hooks["response"].remove(completed)
