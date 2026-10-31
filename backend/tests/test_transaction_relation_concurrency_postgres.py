"""Real blocking PIDs prove locks, not just lucky thread scheduling."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Event
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_transaction_api_concurrency_postgres import blocked
from test_transaction_relations_http_postgres import relations, request, tx

from app.models import Transaction
from app.transactions import relations as service
from app.transactions.contracts import TransactionVoided
from app.transactions.relation_contracts import RefundLimitExceeded, RelationCreate
from app.transactions.service import void_transaction

__all__ = ["upload_setup", "relations"]
_phase: ContextVar[str] = ContextVar("relation_race", default="observer")


@pytest.mark.parametrize("same_key", [False, True])
def test_refund_race_serializes_sum_and_idempotency(
    relations: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    same_key: bool,
) -> None:
    setup = relations
    target, first = tx(setup), tx(setup, "10", "inflow")
    second = first if same_key else tx(setup, "10", "inflow")
    ready, release, waiting = Event(), Event(), Event()
    pids: dict[str, int] = {}
    original = service._refunded_total

    def total(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        if _phase.get() == "holder":
            ready.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic gate timed out")
        return result

    def before(conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if "FROM transactions" in sql and "FOR UPDATE" in sql:
            phase = _phase.get()
            pids[phase] = conn.connection.driver_connection.info.backend_pid
            if phase == "waiter":
                waiting.set()

    def create(source: str, phase: str) -> str:
        token = _phase.set(phase)
        try:
            with Session(setup.engine) as session:
                _, created = service.create_relation(
                    access=setup.access,
                    session=session,
                    transaction_id=UUID(source),
                    data=RelationCreate(
                        to_transaction_id=UUID(target),
                        relation_type="refund_of",
                        amount="10",
                    ),
                )
            return "created" if created else "existing"
        except RefundLimitExceeded:
            return "refund_limit_exceeded"
        finally:
            _phase.reset(token)

    monkeypatch.setattr(service, "_refunded_total", total)
    event.listen(setup.engine, "before_cursor_execute", before)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(create, first, "holder")
            try:
                assert ready.wait(3)
                waiter = pool.submit(create, second, "waiter")
                assert waiting.wait(3)
                assert blocked(setup.engine, pids["waiter"], pids["holder"], waiter)
            finally:
                release.set()
            assert holder.result(timeout=10) == "created"
            assert waiter.result(timeout=10) == (
                "existing" if same_key else "refund_limit_exceeded"
            )
    finally:
        release.set()
        event.remove(setup.engine, "before_cursor_execute", before)
    page = request(setup, "GET", target).json()
    assert len(page["items"]) == 1 and page["refunded_total"] == "10.0000"


@pytest.mark.parametrize("side", ["from", "to"])
def test_create_waits_for_either_parent_and_observes_concurrent_void(
    relations: UploadSetup,
    side: str,
) -> None:
    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    key = UUID(source if side == "from" else target)
    waiting = Event()
    pids: list[int] = []

    def before(conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if (
            _phase.get() == "waiter"
            and "FROM transactions" in sql
            and "FOR UPDATE" in sql
        ):
            pids.append(conn.connection.driver_connection.info.backend_pid)
            waiting.set()

    def create() -> str:
        token = _phase.set("waiter")
        try:
            with Session(setup.engine) as session:
                service.create_relation(
                    access=setup.access,
                    session=session,
                    transaction_id=UUID(source),
                    data=RelationCreate(
                        to_transaction_id=UUID(target),
                        relation_type="refund_of",
                        amount="10",
                    ),
                )
            return "created"
        except TransactionVoided:
            return "voided"
        finally:
            _phase.reset(token)

    event.listen(setup.engine, "before_cursor_execute", before)
    try:
        with Session(setup.engine) as holder, ThreadPoolExecutor(max_workers=1) as pool:
            with holder.begin():
                holder.execute(
                    select(Transaction).where(Transaction.id == key).with_for_update()
                )
                holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
                assert holder_pid is not None
                future = pool.submit(create)
                assert waiting.wait(3)
                assert blocked(setup.engine, pids[0], holder_pid, future)
                # The actual void writer uses the same row lock; its state change
                # is simulated inside this holder to control commit deterministically.
                from sqlalchemy import update

                holder.execute(
                    update(Transaction)
                    .where(Transaction.id == key)
                    .values(status="voided")
                )
            assert future.result(timeout=10) == "voided"
    finally:
        event.remove(setup.engine, "before_cursor_execute", before)
    assert request(setup, "GET", target, "?active=false").json()["items"] == []


def test_actual_void_after_link_preserves_rows(relations: UploadSetup) -> None:
    setup = relations
    source, target = tx(setup, "10", "inflow"), tx(setup)
    with Session(setup.engine) as session:
        saved, _ = service.create_relation(
            access=setup.access,
            session=session,
            transaction_id=UUID(source),
            data=RelationCreate(
                to_transaction_id=UUID(target), relation_type="refund_of", amount="10"
            ),
        )
        void_transaction(
            access=setup.access, session=session, transaction_id=UUID(source)
        )
    page = request(setup, "GET", target, "?active=false").json()
    assert page["items"][0]["id"] == str(saved.id) and not page["items"][0]["active"]
    assert page["refunded_total"] == "0.0000"
