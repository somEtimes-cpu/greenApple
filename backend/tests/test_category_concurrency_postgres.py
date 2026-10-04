import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import Connection, delete, event, select, text
from sqlalchemy.exc import DBAPIError
from test_category_http import HTTPSetup, headers, path
from test_category_http import category_http_setup as _setup

from app.models import Category

category_http_setup = _setup


def wait_for_database_blocker(scenario: Any, name: str) -> None:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with scenario.engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as observer:
            blocked = observer.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name=:name "
                    "AND cardinality(pg_blocking_pids(pid)) > 0"
                ),
                {"name": name},
            )
        if blocked:
            return
        threading.Event().wait(0.01)
    pytest.fail("Actual PostgreSQL lock overlap was not observed within deadline")


@pytest.mark.parametrize("rollback", [False, True])
def test_equivalent_name_requests_overlap_at_database(
    category_http_setup: HTTPSetup, rollback: bool
) -> None:
    scenario, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    entered, release = threading.Event(), threading.Event()
    first = True
    mutex = threading.Lock()
    name, label = str(uuid4()), "pei020-" + str(uuid4())

    def after(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal first
        if statement.startswith("INSERT INTO categories"):
            with mutex:
                leader, first = first, False
            if leader:
                entered.set()
                assert release.wait(4)
                if rollback:
                    raise RuntimeError("Synthetic leader rollback")

    def before(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("INSERT INTO categories"):
            connection.execute(
                text("SELECT set_config('application_name', :label, true)"),
                {"label": label},
            )

    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "before_cursor_execute", before)
    auth = headers(token, pair.a.subject)
    try:
        with ThreadPoolExecutor(max_workers=3) as workers:
            leader = workers.submit(
                client.post,
                path(pair.a.ledger_id),
                headers=auth,
                json={"name": name, "direction_scope": "outflow"},
            )
            try:
                assert entered.wait(3)
                waiter = workers.submit(
                    client.post,
                    path(pair.a.ledger_id),
                    headers=auth,
                    json={"name": name.upper(), "direction_scope": "inflow"},
                )
                wait_for_database_blocker(scenario, label)
                assert not waiter.done()
                # Different ledger is not serialized by a ledger/category mutex.
                independent = workers.submit(
                    client.post,
                    path(pair.b.ledger_id),
                    headers=headers(token, pair.b.subject),
                    json={"name": name, "direction_scope": "both"},
                )
                assert independent.result(timeout=2).status_code == 201
            finally:
                release.set()
            assert leader.result(timeout=5).status_code == (500 if rollback else 201)
            assert waiter.result(timeout=5).status_code == (201 if rollback else 409)
        with scenario.engine.connect() as observer:
            rows = list(
                observer.execute(
                    select(Category.id, Category.ledger_id).where(
                        Category.name.in_((name, name.upper()))
                    )
                ).all()
            )
        assert len(rows) == 2 and {row.ledger_id for row in rows} == {
            pair.a.ledger_id,
            pair.b.ledger_id,
        }
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", after)
        event.remove(engine, "before_cursor_execute", before)
        with scenario.engine.begin() as observer:
            keys = list(
                observer.scalars(
                    select(Category.id).where(
                        Category.ledger_id.in_((pair.a.ledger_id, pair.b.ledger_id)),
                        Category.name.in_((name, name.upper())),
                    )
                )
            )
            if keys:
                observer.execute(delete(Category).where(Category.id.in_(keys)))


@pytest.mark.parametrize(
    "race", ["same_field", "disjoint", "deactivate_reactivate", "rename_collision"]
)
def test_production_row_lock_orders_mutations(
    category_http_setup: HTTPSetup, race: str
) -> None:
    scenario, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with scenario.engine.begin() as connection:
        key = scenario.insert_category(
            connection, ledger_id=pair.a.ledger_id, name="First", direction_scope="both"
        )
        other = scenario.insert_category(
            connection,
            ledger_id=pair.a.ledger_id,
            name="Second",
            direction_scope="both",
        )
    entered, release = threading.Event(), threading.Event()
    label = "pei020-" + str(uuid4())
    leader_thread: int | None = None
    mutex = threading.Lock()

    def before(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("SELECT categories") and "FOR UPDATE" in statement:
            connection.execute(
                text("SELECT set_config('application_name', :label, true)"),
                {"label": label},
            )

    def after(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal leader_thread
        if statement.startswith("UPDATE categories"):
            with mutex:
                if leader_thread is None:
                    leader_thread = threading.get_ident()
                leader = leader_thread == threading.get_ident()
            if leader:
                entered.set()
                assert release.wait(4)

    auth = headers(token, pair.a.subject)
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            leader = (
                workers.submit(client.delete, path(pair.a.ledger_id, key), headers=auth)
                if race == "deactivate_reactivate"
                else workers.submit(
                    client.patch,
                    path(pair.a.ledger_id, key),
                    headers=auth,
                    json=dict[str, object]({"name": "Occupied"})
                    if race == "rename_collision"
                    else {"sort_order": 10}
                    if race == "disjoint"
                    else {"name": "Leader"},
                )
            )
            try:
                assert entered.wait(3)
                waiter = workers.submit(
                    client.patch,
                    path(
                        pair.a.ledger_id, other if race == "rename_collision" else key
                    ),
                    headers=auth,
                    json={"name": "OCCUPIED", "sort_order": 999}
                    if race == "rename_collision"
                    else {"is_active": True}
                    if race == "deactivate_reactivate"
                    else {"is_active": False}
                    if race == "disjoint"
                    else {"name": "Waiter"},
                )
                wait_for_database_blocker(scenario, label)
                assert not waiter.done()
            finally:
                release.set()
            assert leader.result(timeout=5).status_code == (
                204 if race == "deactivate_reactivate" else 200
            )
            assert waiter.result(timeout=5).status_code == (
                409 if race == "rename_collision" else 200
            )
        with scenario.engine.connect() as observer:
            row = observer.execute(
                select(Category.name, Category.sort_order, Category.is_active).where(
                    Category.id == key
                )
            ).one()
            unchanged_other = observer.execute(
                select(Category.name, Category.sort_order).where(Category.id == other)
            ).one()
        if race == "same_field":
            assert row.name == "Waiter"
        elif race == "disjoint":
            assert row.sort_order == 10 and not row.is_active
        elif race == "deactivate_reactivate":
            assert row.is_active
        else:
            assert row.name == "Occupied" and tuple(unchanged_other) == ("Second", 0)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)


@pytest.mark.parametrize("kind", ["lock", "statement"])
def test_real_category_timeouts_roll_back(
    category_http_setup: HTTPSetup, kind: str
) -> None:
    scenario, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with scenario.engine.begin() as connection:
        key = scenario.insert_category(
            connection,
            ledger_id=pair.a.ledger_id,
            name="Original",
            direction_scope="both",
        )
    states: list[str] = []
    label = "pei020-" + str(uuid4())

    def before(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith("SELECT categories") and "FOR UPDATE" in statement:
            connection.exec_driver_sql("SET LOCAL lock_timeout = '300ms'")
            connection.execute(
                text("SELECT set_config('application_name', :label, true)"),
                {"label": label},
            )

    def after(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if kind == "statement" and statement.startswith("UPDATE categories"):
            connection.exec_driver_sql("SET LOCAL statement_timeout = '100ms'")
            connection.exec_driver_sql("SELECT pg_sleep(10)")

    def error(context: Any) -> None:
        original = context.original_exception
        if isinstance(original, DBAPIError):
            # Outer event propagation is not a second PostgreSQL failure.
            return
        states.append(str(getattr(original, "sqlstate", None)))

    for name, callback in (
        ("before_cursor_execute", before),
        ("after_cursor_execute", after),
        ("handle_error", error),
    ):
        event.listen(engine, name, callback)
    try:
        with (
            scenario.engine.connect() as holder,
            holder.begin(),
            ThreadPoolExecutor(max_workers=1) as workers,
        ):
            if kind == "lock":
                holder.execute(
                    select(Category.id).where(Category.id == key).with_for_update()
                )
            future = workers.submit(
                client.patch,
                path(pair.a.ledger_id, key),
                headers=headers(token, pair.a.subject),
                json={"name": "Changed", "is_active": False},
            )
            if kind == "lock":
                wait_for_database_blocker(scenario, label)
            result = future.result(timeout=4)
        assert result.status_code == 503 and result.headers["retry-after"] == "1"
        assert states == ["55P03" if kind == "lock" else "57014"]
        with scenario.engine.connect() as observer:
            row = observer.execute(
                select(Category.name, Category.is_active).where(Category.id == key)
            ).one()
        assert tuple(row) == ("Original", True), (
            "Real PostgreSQL timeout must roll back the whole PATCH"
        )
    finally:
        for name, callback in (
            ("before_cursor_execute", before),
            ("after_cursor_execute", after),
            ("handle_error", error),
        ):
            event.remove(engine, name, callback)
