"""Real PostgreSQL blocking proves reimbursement caps and totals serialize."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Event
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_reimbursements_http_postgres import (
    group,
    member,
    reimbursements,
    request,
)
from test_transaction_api_concurrency_postgres import blocked
from test_transaction_relations_http_postgres import tx

from app.models import ReimbursementGroup, Transaction
from app.reimbursements import service
from app.reimbursements.contracts import (
    ExpensePut,
    PaymentPut,
    ReimbursementConflict,
    ReimbursementLimitExceeded,
)
from app.transactions.contracts import TransactionVoided

__all__ = ["upload_setup", "reimbursements"]
_phase: ContextVar[str] = ContextVar("reimbursement_race", default="observer")


@pytest.mark.parametrize("expense", [False, True])
@pytest.mark.parametrize("same_group", [False, True])
def test_two_claims_for_last_five_serialize_on_transaction(
    reimbursements: UploadSetup,
    monkeypatch: pytest.MonkeyPatch,
    expense: bool,
    same_group: bool,
) -> None:
    setup = reimbursements
    transaction = tx(setup, "10", "outflow" if expense else "inflow")
    kind = "expenses" if expense else "payments"
    amount = "reimbursable_amount" if expense else "applied_amount"
    occupied, first = group(setup), group(setup)
    second = first if same_group else group(setup)
    assert (
        member(setup, occupied, transaction, kind, json={amount: "5"}).status_code
        == 200
    )
    ready, release, waiting = Event(), Event(), Event()
    pids: dict[str, int] = {}
    original = service._claimed_total

    def total(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        if _phase.get() == "holder":
            ready.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic reimbursement gate timed out")
        return result

    def before(conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if "FROM transactions" in sql and "FOR UPDATE" in sql:
            phase = _phase.get()
            pids[phase] = conn.connection.driver_connection.info.backend_pid
            if phase == "waiter":
                waiting.set()

    def attach(key: str, phase: str) -> str:
        token = _phase.set(phase)
        try:
            with Session(setup.engine) as session:
                service.put_member(
                    access=setup.access,
                    session=session,
                    group_id=UUID(key),
                    transaction_id=UUID(transaction),
                    data=ExpensePut(reimbursable_amount="5")
                    if expense
                    else PaymentPut(applied_amount="5"),
                )
            return "saved"
        except ReimbursementLimitExceeded:
            return "limit_exceeded"
        finally:
            _phase.reset(token)

    monkeypatch.setattr(service, "_claimed_total", total)
    event.listen(setup.engine, "before_cursor_execute", before)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(attach, first, "holder")
            try:
                assert ready.wait(3)
                waiter = pool.submit(attach, second, "waiter")
                assert waiting.wait(3)
                assert blocked(setup.engine, pids["waiter"], pids["holder"], waiter)
            finally:
                release.set()
            assert holder.result(timeout=10) == "saved"
            assert waiter.result(timeout=10) == (
                "saved" if same_group else "limit_exceeded"
            )
    finally:
        release.set()
        event.remove(setup.engine, "before_cursor_execute", before)
    assert len(request(setup, "GET", f"/{first}").json()[kind]) == 1
    assert len(request(setup, "GET", f"/{second}").json()[kind]) == (
        1 if same_group else 0
    )


def test_distinct_payments_serialize_on_group_and_recompute_complete_sum(
    reimbursements: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = reimbursements
    key = group(setup)
    first, second = tx(setup, "5", "inflow"), tx(setup, "5", "inflow")
    ready, release, waiting = Event(), Event(), Event()
    pids: dict[str, int] = {}
    original = service._claimed_total

    def total(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        if _phase.get() == "holder":
            ready.set()
            if not release.wait(5):
                raise RuntimeError("Synthetic reimbursement gate timed out")
        return result

    def before(conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if "FROM reimbursement_groups" in sql and "FOR UPDATE" in sql:
            phase = _phase.get()
            pids[phase] = conn.connection.driver_connection.info.backend_pid
            if phase == "waiter":
                waiting.set()

    def attach(transaction: str, phase: str) -> str:
        token = _phase.set(phase)
        try:
            with Session(setup.engine) as session:
                return service.put_member(
                    access=setup.access,
                    session=session,
                    group_id=UUID(key),
                    transaction_id=UUID(transaction),
                    data=PaymentPut(applied_amount="5"),
                ).reimbursed_amount
        finally:
            _phase.reset(token)

    monkeypatch.setattr(service, "_claimed_total", total)
    event.listen(setup.engine, "before_cursor_execute", before)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(attach, first, "holder")
            try:
                assert ready.wait(3)
                waiter = pool.submit(attach, second, "waiter")
                assert waiting.wait(3)
                assert blocked(setup.engine, pids["waiter"], pids["holder"], waiter)
            finally:
                release.set()
            assert holder.result(timeout=10) == "5.0000"
            assert waiter.result(timeout=10) == "10.0000"
    finally:
        release.set()
        event.remove(setup.engine, "before_cursor_execute", before)
    assert request(setup, "GET", f"/{key}").json()["reimbursed_amount"] == "10.0000"


@pytest.mark.parametrize("parent", ["transaction", "group"])
def test_attach_waits_for_parent_lock_and_observes_void_or_cancellation(
    reimbursements: UploadSetup, parent: str
) -> None:
    setup = reimbursements
    key, transaction = group(setup), tx(setup, "5", "inflow")
    model = Transaction if parent == "transaction" else ReimbursementGroup
    parent_id = UUID(transaction if parent == "transaction" else key)
    waiting = Event()
    pids: list[int] = []

    def before(conn: Any, _cursor: Any, sql: str, *_args: Any) -> None:
        if (
            _phase.get() == "waiter"
            and f"FROM {model.__tablename__}" in sql
            and "FOR UPDATE" in sql
        ):
            pids.append(conn.connection.driver_connection.info.backend_pid)
            waiting.set()

    def attach() -> str:
        token = _phase.set("waiter")
        try:
            with Session(setup.engine) as session:
                service.put_member(
                    access=setup.access,
                    session=session,
                    group_id=UUID(key),
                    transaction_id=UUID(transaction),
                    data=PaymentPut(applied_amount="5"),
                )
            return "saved"
        except TransactionVoided:
            return "voided"
        except ReimbursementConflict:
            return "cancelled"
        finally:
            _phase.reset(token)

    event.listen(setup.engine, "before_cursor_execute", before)
    try:
        with Session(setup.engine) as holder, ThreadPoolExecutor(max_workers=1) as pool:
            with holder.begin():
                holder.execute(
                    select(model).where(model.id == parent_id).with_for_update()
                )
                holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
                assert holder_pid is not None
                future = pool.submit(attach)
                assert waiting.wait(3)
                assert blocked(setup.engine, pids[0], holder_pid, future)
                # Hold the same row as the real writer while controlling its commit.
                holder.execute(
                    update(model)
                    .where(model.id == parent_id)
                    .values(
                        status="voided" if parent == "transaction" else "cancelled",
                    )
                )
            assert future.result(timeout=10) == (
                "voided" if parent == "transaction" else "cancelled"
            )
    finally:
        event.remove(setup.engine, "before_cursor_execute", before)
    assert request(setup, "GET", f"/{key}").json()["payments"] == []
