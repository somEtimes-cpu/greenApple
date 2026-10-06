import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from payment_method_support import (
    ensure,
    methods,
    private_failures,
    snapshot,
    unchanged,
)
from sqlalchemy import Connection, event, select, text
from sqlalchemy.exc import DBAPIError
from test_category_http import HTTPSetup, headers
from test_payment_method_http import payment_path
from test_payment_method_support import ambiguity_setup as _setup

from app.models import PaymentMethod

ambiguity_setup = _setup


def blocked(scenario: Any, label: str) -> bool:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with scenario.engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as observer:
            count = observer.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name=:label "
                    "AND cardinality(pg_blocking_pids(pid)) > 0"
                ),
                {"label": label},
            )
        if count:
            return True
        threading.Event().wait(0.01)
    return False


def payment_clause(context: Any) -> Any:
    compiled = context.compiled
    if compiled is None:
        return None
    clause = compiled.statement
    tables = (
        clause.get_final_froms()
        if getattr(clause, "is_select", False)
        else [getattr(clause, "table", None)]
    )
    return (
        clause
        if any(getattr(table, "name", None) == "payment_methods" for table in tables)
        else None
    )


@private_failures
def test_identical_card_inserts_overlap_without_false_uniqueness(
    ambiguity_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token_for = ambiguity_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    count, mutex = 0, threading.Lock()
    entered, release = threading.Event(), threading.Event()

    def gate(
        connection: Any,
        cursor: Any,
        statement: Any,
        params: Any,
        context: Any,
        many: bool,
    ) -> None:
        nonlocal count
        clause = payment_clause(context)
        if clause is not None and getattr(clause, "is_insert", False):
            with mutex:
                count += 1
                if count == 2:
                    entered.set()
            ensure(release.wait(4))

    event.listen(engine, "after_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [
                workers.submit(
                    client.post,
                    payment_path(pair.a.ledger_id),
                    headers=headers(token_for, pair.a.subject),
                    json={"type": "card", "last_four": "0012", "nickname": "Same"},
                )
                for _ in range(2)
            ]
            try:
                ensure(entered.wait(3) and all(not future.done() for future in futures))
                with scenario.engine.connect() as observer:
                    ensure(not list(observer.execute(select(PaymentMethod))))
            finally:
                release.set()
            responses = [future.result(timeout=5) for future in futures]
            ensure(all(response.status_code == 201 for response in responses))
            ensure(responses[0].json()["id"] != responses[1].json()["id"])
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", gate)


@pytest.mark.parametrize("rollback", [False, True])
@private_failures
def test_cash_insert_overlap_and_independent_ledger_progress(
    ambiguity_setup: HTTPSetup, rollback: bool
) -> None:
    scenario, pair, client, token_for = ambiguity_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    entered, release = threading.Event(), threading.Event()
    first, mutex = True, threading.Lock()
    label = "pei021-" + uuid4().hex

    def before(
        connection: Connection,
        cursor: Any,
        sql: Any,
        params: Any,
        context: Any,
        many: bool,
    ) -> None:
        clause = payment_clause(context)
        if clause is not None and getattr(clause, "is_insert", False):
            connection.exec_driver_sql(
                "SELECT set_config('application_name', %s, true)", (label,)
            )

    def after(
        connection: Connection,
        cursor: Any,
        sql: Any,
        params: Any,
        context: Any,
        many: bool,
    ) -> None:
        nonlocal first
        clause = payment_clause(context)
        if clause is not None and getattr(clause, "is_insert", False):
            with mutex:
                leader, first = first, False
            if leader:
                entered.set()
                ensure(release.wait(4))
                if rollback:
                    raise RuntimeError("Synthetic leader rollback")

    for name, callback in (
        ("before_cursor_execute", before),
        ("after_cursor_execute", after),
    ):
        event.listen(engine, name, callback)
    try:
        with ThreadPoolExecutor(max_workers=3) as workers:
            leader = workers.submit(
                client.post,
                payment_path(pair.a.ledger_id),
                headers=headers(token_for, pair.a.subject),
                json={"type": "cash"},
            )
            try:
                ensure(entered.wait(3))
                waiter = workers.submit(
                    client.post,
                    payment_path(pair.a.ledger_id),
                    headers=headers(token_for, pair.a.subject),
                    json={"type": "cash"},
                )
                overlap = blocked(scenario, label)
                independent = workers.submit(
                    client.post,
                    payment_path(pair.b.ledger_id),
                    headers=headers(token_for, pair.b.subject),
                    json={"type": "cash"},
                )
                ensure(independent.result(timeout=2).status_code == 201)
            finally:
                release.set()
            ensure(leader.result(timeout=5).status_code == (500 if rollback else 201))
            ensure(waiter.result(timeout=5).status_code == (201 if rollback else 409))
            ensure(overlap)
        with scenario.engine.connect() as observer:
            rows = list(
                observer.execute(
                    select(PaymentMethod.ledger_id).where(PaymentMethod.type == "cash")
                )
            )
        ensure(
            len(rows) == 2
            and {row.ledger_id for row in rows} == {pair.a.ledger_id, pair.b.ledger_id}
        )
    finally:
        release.set()
        for name, callback in (
            ("before_cursor_execute", before),
            ("after_cursor_execute", after),
        ):
            event.remove(engine, name, callback)


@pytest.mark.parametrize(
    "race", ["same_field", "disjoint", "deactivate_reactivate", "merged_digits"]
)
@private_failures
def test_scoped_row_lock_serializes_latest_merged_candidate(
    ambiguity_setup: HTTPSetup, race: str
) -> None:
    scenario, pair, client, token_for = ambiguity_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id,
            type="card",
            last_four="0012",
            nickname="1" * 5 if race == "merged_digits" else "Before",
        )
        independent_key = owned.commit_method(
            ledger_id=pair.a.ledger_id,
            type="card",
            last_four="0012",
            nickname="Independent",
        )
        entered, release, mutex = threading.Event(), threading.Event(), threading.Lock()
        leader_thread: int | None = None
        label = "pei021-" + uuid4().hex

        def before(
            connection: Connection,
            cursor: Any,
            sql: Any,
            params: Any,
            context: Any,
            many: bool,
        ) -> None:
            clause = payment_clause(context)
            if (
                clause is not None
                and getattr(clause, "is_select", False)
                and clause._for_update_arg is not None
            ):
                connection.exec_driver_sql(
                    "SELECT set_config('application_name', %s, true)", (label,)
                )

        def after(
            connection: Connection,
            cursor: Any,
            sql: Any,
            params: Any,
            context: Any,
            many: bool,
        ) -> None:
            nonlocal leader_thread
            clause = payment_clause(context)
            if clause is not None and getattr(clause, "is_update", False):
                with mutex:
                    if leader_thread is None:
                        leader_thread = threading.get_ident()
                    leader = leader_thread == threading.get_ident()
                if leader:
                    entered.set()
                    ensure(release.wait(4))

        for name, callback in (
            ("before_cursor_execute", before),
            ("after_cursor_execute", after),
        ):
            event.listen(engine, name, callback)
        auth = headers(token_for, pair.a.subject)
        try:
            with ThreadPoolExecutor(max_workers=3) as workers:
                leader = workers.submit(
                    client.delete if race == "deactivate_reactivate" else client.patch,
                    payment_path(pair.a.ledger_id, key),
                    headers=auth,
                    **(
                        {}
                        if race == "deactivate_reactivate"
                        else {
                            "json": {"network": "2" * 6}
                            if race == "merged_digits"
                            else {"nickname": "Leader"}
                        }
                    ),
                )
                try:
                    ensure(entered.wait(3))
                    waiter_data: dict[str, object] = (
                        {"institution": "3"}
                        if race == "merged_digits"
                        else {"active": True}
                        if race == "deactivate_reactivate"
                        else {"active": False}
                        if race == "disjoint"
                        else {"nickname": "Waiter"}
                    )
                    waiter = workers.submit(
                        client.patch,
                        payment_path(pair.a.ledger_id, key),
                        headers=auth,
                        json=waiter_data,
                    )
                    ensure(blocked(scenario, label) and not waiter.done())
                    independent = workers.submit(
                        client.patch,
                        payment_path(pair.a.ledger_id, independent_key),
                        headers=auth,
                        json={"nickname": "Progress"},
                    )
                    ensure(independent.result(timeout=2).status_code == 200)
                finally:
                    release.set()
                ensure(
                    leader.result(timeout=5).status_code
                    == (204 if race == "deactivate_reactivate" else 200)
                )
                ensure(
                    waiter.result(timeout=5).status_code
                    == (422 if race == "merged_digits" else 200)
                )
            with scenario.engine.connect() as observer:
                row = observer.execute(
                    select(
                        PaymentMethod.nickname,
                        PaymentMethod.network,
                        PaymentMethod.institution,
                        PaymentMethod.active,
                    ).where(PaymentMethod.id == key)
                ).one()
            if race == "same_field":
                ensure(row.nickname == "Waiter")
            elif race == "disjoint":
                ensure(row.nickname == "Leader" and not row.active)
            elif race == "deactivate_reactivate":
                ensure(row.active)
            else:
                ensure(
                    row.nickname == "1" * 5
                    and row.network == "2" * 6
                    and row.institution is None
                )
        finally:
            release.set()
            for name, callback in (
                ("before_cursor_execute", before),
                ("after_cursor_execute", after),
            ):
                event.remove(engine, name, callback)


@pytest.mark.parametrize("kind", ["lock", "statement"])
@private_failures
def test_real_payment_timeouts_have_sqlstate_and_rollback(
    ambiguity_setup: HTTPSetup, kind: str
) -> None:
    scenario, pair, client, token_for = ambiguity_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="card", last_four="0012", nickname="Before"
        )
        before_state = snapshot(scenario.engine)
        states: list[str | None] = []

        def before(
            connection: Connection,
            cursor: Any,
            sql: Any,
            params: Any,
            context: Any,
            many: bool,
        ) -> None:
            clause = payment_clause(context)
            if clause is not None:
                connection.exec_driver_sql("SET LOCAL lock_timeout = '100ms'")
                connection.exec_driver_sql("SET LOCAL statement_timeout = '300ms'")

        def after(
            connection: Connection,
            cursor: Any,
            sql: Any,
            params: Any,
            context: Any,
            many: bool,
        ) -> None:
            clause = payment_clause(context)
            if (
                kind == "statement"
                and clause is not None
                and getattr(clause, "is_update", False)
            ):
                connection.exec_driver_sql("SELECT pg_sleep(1)")

        def error(context: Any) -> None:
            if isinstance(context.original_exception, DBAPIError):
                return  # The outer wrapper is not a second PostgreSQL error.
            states.append(getattr(context.original_exception, "sqlstate", None))

        listeners = (
            ("before_cursor_execute", before),
            ("after_cursor_execute", after),
            ("handle_error", error),
        )
        for name, callback in listeners:
            event.listen(engine, name, callback)
        try:
            with (
                scenario.engine.connect() as holder,
                holder.begin(),
                ThreadPoolExecutor(max_workers=1) as workers,
            ):
                if kind == "lock":
                    holder.execute(
                        select(PaymentMethod.id)
                        .where(PaymentMethod.id == key)
                        .with_for_update()
                    )
                future = workers.submit(
                    client.patch,
                    payment_path(pair.a.ledger_id, key),
                    headers=headers(token_for, pair.a.subject),
                    json={"nickname": "After", "active": False},
                )
                response = future.result(timeout=4)
            ensure(
                response.status_code == 503 and response.headers["retry-after"] == "1"
            )
            ensure(states == ["55P03" if kind == "lock" else "57014"])
            unchanged(scenario.engine, before_state)
        finally:
            for name, callback in listeners:
                event.remove(engine, name, callback)
