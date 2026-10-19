"""Independent target authorization, owner, failure and serialization proofs."""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from importlib import import_module
from threading import Event
from time import monotonic
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import pytest
from conftest import migration_config
from monthly_target_support import (
    TargetMutationWitness,
    TargetSetup,
    observe_mutation,
    snapshot_targets,
    target_path,
)
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import owned_database
from transaction_api_support import snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from alembic import command
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, LedgerNotFound
from app.models import AuditEvent
from app.monthly_targets.contracts import MonthlyTargetResponse, TargetCleared

pytest_plugins = [
    "transaction_support",
    "transaction_api_support",
    "monthly_target_support",
]

_phase: ContextVar[str] = ContextVar("monthly_target_test_phase", default="observer")


def modules() -> tuple[Any, Any, Any]:
    # No future product import runs during initial schema-RED collection.
    return (
        import_module("app.monthly_targets.service"),
        import_module("app.monthly_targets.contracts"),
        import_module("app.models.monthly_target").MonthlyTarget,
    )


def create_data(**changes: Any) -> Any:
    _, contracts, _ = modules()
    return contracts.MonthlyTargetCreate.model_validate(
        {
            "month": "2026-09",
            "currency": "USD",
            "target_amount": "12.3456",
            "notes": "Private target note",
            **changes,
        }
    )


def mutate(
    setup: TargetSetup,
    operation: Literal["create", "patch", "clear"],
    *,
    access: LedgerAccess | None = None,
    target_id: UUID | None = None,
    values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    service, contracts, _ = modules()
    authorized = access or setup.base.access()
    request = (
        create_data(**(values or {}))
        if operation == "create"
        else contracts.MonthlyTargetPatch.model_validate(values)
        if operation == "patch"
        else None
    )
    event_name: Literal[
        "monthly_target.created", "monthly_target.updated", "monthly_target.cleared"
    ] = (
        "monthly_target.created"
        if operation == "create"
        else "monthly_target.updated"
        if operation == "patch"
        else "monthly_target.cleared"
    )
    witness = None
    try:
        with observe_mutation(
            setup.base.engine,
            access=authorized,
            target_id=target_id,
            event_type=event_name,
        ) as witness:
            with Session(setup.base.engine) as session:
                if operation == "create":
                    body = service.create_monthly_target(
                        access=authorized,
                        session=session,
                        data=request,
                    )
                elif operation == "patch":
                    body = service.update_monthly_target(
                        access=authorized,
                        session=session,
                        target_id=target_id,
                        data=request,
                    )
                else:
                    body = service.clear_monthly_target(
                        access=authorized,
                        session=session,
                        target_id=target_id,
                    )
    finally:
        if witness is not None:
            setup.reconcile(witness)
    ensure(isinstance(body, (MonthlyTargetResponse, TargetCleared)))
    return cast(dict[str, Any], body.model_dump(mode="json"))


def read(setup: TargetSetup, *, access: LedgerAccess | None = None) -> dict[str, Any]:
    service, contracts, _ = modules()
    authorized = access or setup.base.access()
    with Session(setup.base.engine) as session:
        return cast(
            dict[str, Any],
            (
                service.get_monthly_target(
                    access=authorized,
                    session=session,
                    selection=contracts.TargetSelectionQuery(
                        month="2026-09", currency="USD"
                    ),
                )
            ).model_dump(mode="json"),
        )


def events(setup: TargetSetup, key: UUID) -> list[Any]:
    with setup.base.engine.connect() as observer:
        return list(
            observer.execute(
                select(AuditEvent)
                .where(AuditEvent.resource_id == key)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).mappings()
        )


def blocked(engine: Engine, waiter: int, holder: int, future: Future[Any]) -> bool:
    deadline = monotonic() + 3
    with engine.connect() as observer:
        while monotonic() < deadline:
            if holder in observer.scalar(
                text("SELECT pg_blocking_pids(:pid)"), {"pid": waiter}
            ):
                return True
            if future.done():
                return False
    return False


def phased(name: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
    token = _phase.set(name)
    try:
        return fn(*args, **kwargs)
    finally:
        _phase.reset(token)


@contextmanager
def cursor_gate(engine: Engine, *, table_name: str, phase: str) -> Any:
    ready, release = Event(), Event()
    pids: list[int] = []

    def after(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _phase.get() != phase or ready.is_set():
            return
        compiled = getattr(context, "compiled", None)
        sql = str(compiled.statement) if compiled is not None else ""
        if table_name not in sql:
            return
        # Only the live callback inspects SQL; no private SQL/parameters escape it.
        pids.append(connection.connection.driver_connection.info.backend_pid)
        ready.set()
        if not release.wait(8):
            raise RuntimeError("Synthetic monthly target gate timed out")

    event.listen(engine, "after_cursor_execute", after)
    try:
        yield ready, release, pids
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", after)


@private_transaction_failures
def test_target_service_current_real_roles_and_foreign_child_scope(
    monthly_target_setup: TargetSetup,
) -> None:
    # Bug caught: trusting UI roles or looking up an item globally by UUID.
    setup = monthly_target_setup
    service, contracts, _ = modules()
    shared = setup.base.pair.shared_ledger_id
    ensure(shared is not None)
    shared = cast(UUID, shared)
    editor = setup.base.access("a", ledger_id=shared)
    viewer = setup.base.access("b", ledger_id=shared)
    own = mutate(setup, "create")
    foreign = mutate(setup, "create", access=setup.base.access("b"))
    shared_row = mutate(setup, "create", access=editor)
    ensure(read(setup, access=viewer)["target"] == shared_row)
    before = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    for operation in ("create", "patch", "clear"):
        with (
            Session(setup.base.engine) as session,
            pytest.raises(InsufficientLedgerRole),
        ):
            if operation == "create":
                service.create_monthly_target(
                    access=viewer, session=session, data=create_data()
                )
            elif operation == "patch":
                service.update_monthly_target(
                    access=viewer,
                    session=session,
                    target_id=UUID(shared_row["id"]),
                    data=contracts.MonthlyTargetPatch(notes="Denied private note"),
                )
            else:
                service.clear_monthly_target(
                    access=viewer,
                    session=session,
                    target_id=UUID(shared_row["id"]),
                )
    for key in (UUID(foreign["id"]), uuid4()):
        with (
            Session(setup.base.engine) as session,
            pytest.raises(contracts.MonthlyTargetNotFound),
        ):
            service.update_monthly_target(
                access=setup.base.access(),
                session=session,
                target_id=key,
                data=contracts.MonthlyTargetPatch(notes="Denied private note"),
            )
        with (
            Session(setup.base.engine) as session,
            pytest.raises(contracts.MonthlyTargetNotFound),
        ):
            service.clear_monthly_target(
                access=setup.base.access(), session=session, target_id=key
            )
    ensure(snapshot_targets(setup.base.engine) == before)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
    setup.base.scenario.commit_role_change(
        user_id=setup.base.pair.a.user_id,
        ledger_id=shared,
        role="viewer",
    )
    downgraded = setup.base.access("a", ledger_id=shared)
    ensure(downgraded.role == "viewer")
    with Session(setup.base.engine) as session, pytest.raises(InsufficientLedgerRole):
        service.clear_monthly_target(
            access=downgraded, session=session, target_id=UUID(shared_row["id"])
        )
    setup.base.scenario.commit_membership_removal(
        user_id=setup.base.pair.b.user_id, ledger_id=shared
    )
    with pytest.raises(LedgerNotFound):
        setup.base.access("b", ledger_id=shared)
    ensure(read(setup)["target"] == own)


@pytest.mark.parametrize("operation", ["create", "patch", "clear"])
@pytest.mark.parametrize("failure", ["audit", "materialization"])
@private_transaction_failures
def test_target_audit_and_materialization_failure_roll_back_all_owned_state(
    monthly_target_setup: TargetSetup,
    monkeypatch: pytest.MonkeyPatch,
    operation: Literal["create", "patch", "clear"],
    failure: str,
) -> None:
    # Bug caught: committing a reference separately from audit/response validation.
    setup = monthly_target_setup
    service, contracts, _ = modules()
    key = None if operation == "create" else UUID(mutate(setup, "create")["id"])
    before = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    known_targets, known_audits = set(setup.targets), set(setup.audits)
    original_uuid = service.uuid4
    original_commit = setup.base.engine.dialect.do_commit
    original_rollback = setup.base.engine.dialect.do_rollback
    attempted = 0

    def audit_failure(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> tuple[Any, Any]:
        nonlocal attempted
        compiled = getattr(context, "compiled", None)
        table = getattr(getattr(compiled, "statement", None), "table", None)
        if context.isinsert and getattr(table, "name", None) == "audit_events":
            attempted += 1
            parameters = {**parameters, "event_type": None}
        return statement, parameters

    def fail_materialization(*args: Any, **kwargs: Any) -> str:
        nonlocal attempted
        attempted += 1
        raise RuntimeError("Synthetic monthly target materialization failure")

    with monkeypatch.context() as patch:
        error: type[Exception]
        if failure == "audit":
            event.listen(
                setup.base.engine, "before_cursor_execute", audit_failure, retval=True
            )
            error = DBAPIError
        else:
            response_type = (
                contracts.TargetCleared
                if operation == "clear"
                else contracts.MonthlyTargetResponse
            )
            patch.setattr(
                response_type,
                "__init__" if operation == "clear" else "model_validate",
                fail_materialization,
            )
            error = RuntimeError
        try:
            with pytest.raises(error):
                mutate(
                    setup,
                    operation,
                    target_id=key,
                    values={"target_amount": "77.7777"},
                )
        finally:
            if failure == "audit":
                event.remove(setup.base.engine, "before_cursor_execute", audit_failure)
    ensure(attempted == 1)
    ensure(service.uuid4 is original_uuid)
    ensure(setup.base.engine.dialect.do_commit == original_commit)
    ensure(setup.base.engine.dialect.do_rollback == original_rollback)
    ensure(setup.targets == known_targets and setup.audits == known_audits)
    ensure(snapshot_targets(setup.base.engine) == before)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)


@private_transaction_failures
def test_target_get_is_one_scoped_read_and_mutations_keep_scope_in_sql(
    monthly_target_setup: TargetSetup,
) -> None:
    # Bug caught: reading/locking globally then filtering a private row in Python.
    setup = monthly_target_setup
    service, contracts, _ = modules()
    key = UUID(mutate(setup, "create")["id"])
    foreign = UUID(mutate(setup, "create", access=setup.base.access("b"))["id"])
    access = setup.base.access()
    checks: list[bool] = []
    settings: list[tuple[object, ...]] = []
    mode = "read"

    def before(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _phase.get() != "resource" or getattr(context, "compiled", None) is None:
            return
        sql = str(context.compiled.statement)
        if "monthly_targets" not in sql:
            return
        # Keep only booleans; never retain SQL, bindings or private resource IDs.
        where = sql.partition("WHERE")[2]
        is_create = context.isinsert
        values = tuple(parameters.values()) if isinstance(parameters, dict) else ()
        checks.append(
            not is_create
            and "monthly_targets.ledger_id" in where
            and access.ledger_id in values
            and (
                (
                    "monthly_targets.month" in where
                    and "monthly_targets.currency" in where
                )
                if mode == "read"
                else "monthly_targets.id" in where
            )
            and (mode == "read" or key in values or foreign in values)
        )
        settings.append(
            tuple(
                connection.exec_driver_sql(
                    "SELECT current_setting('transaction_isolation'), "
                    "current_setting('transaction_read_only'), "
                    "current_setting('TimeZone'), "
                    "current_setting('lock_timeout'), "
                    "current_setting('statement_timeout')"
                ).one()
            )
        )

    predecessor = snapshot_aggregate_database(setup.base.engine)
    targets = snapshot_targets(setup.base.engine)
    event.listen(setup.base.engine, "before_cursor_execute", before)
    try:
        selected = phased("resource", read, setup, access=access)
        ensure(selected["target"]["id"] == str(key))
        ensure(len(checks) == 1 and all(checks))
        ensure(settings == [("read committed", "on", "UTC", "5s", "10s")])
        checks.clear()
        settings.clear()
        mode = "mutation"
        for operation in ("patch", "clear"):
            with (
                Session(setup.base.engine) as session,
                pytest.raises(contracts.MonthlyTargetNotFound),
            ):
                if operation == "patch":
                    phased(
                        "resource",
                        service.update_monthly_target,
                        access=access,
                        session=session,
                        target_id=foreign,
                        data=contracts.MonthlyTargetPatch(notes="Denied scoped note"),
                    )
                else:
                    phased(
                        "resource",
                        service.clear_monthly_target,
                        access=access,
                        session=session,
                        target_id=foreign,
                    )
        ensure(len(checks) == 2 and all(checks))
        ensure(
            all(
                item == ("read committed", "off", "UTC", "5s", "10s")
                for item in settings
            )
        )
        ensure(snapshot_targets(setup.base.engine) == targets)
        ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
        operations: tuple[
            tuple[Any, Literal["monthly_target.updated", "monthly_target.cleared"]], ...
        ] = (
            (service.update_monthly_target, "monthly_target.updated"),
            (service.clear_monthly_target, "monthly_target.cleared"),
        )
        for operation, event_name in operations:
            with observe_mutation(
                setup.base.engine,
                access=access,
                target_id=key,
                event_type=event_name,
            ) as witness:
                with Session(setup.base.engine) as session:
                    arguments: dict[str, Any] = {
                        "access": access,
                        "session": session,
                        "target_id": key,
                    }
                    if event_name == "monthly_target.updated":
                        arguments["data"] = contracts.MonthlyTargetPatch(
                            notes="Changed scoped private note"
                        )
                    phased("resource", operation, **arguments)
            setup.reconcile(witness)
        ensure(len(checks) == 6 and all(checks))
        ensure(
            all(
                item == ("read committed", "off", "UTC", "5s", "10s")
                for item in settings
            )
        )
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", before)
    ensure(read(setup, access=access)["target"] is None)
    ensure(len(events(setup, key)) == 3)
    with setup.base.engine.connect() as observer:
        ensure(observer.exec_driver_sql("SHOW lock_timeout").scalar_one() == "0")
        ensure(observer.exec_driver_sql("SHOW statement_timeout").scalar_one() == "0")
    ensure(target_path(access.ledger_id, key).endswith(str(key)))


@private_transaction_failures
def test_target_provisional_keys_grant_no_cleanup_rights(
    monthly_target_setup: TargetSetup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bug caught: adopting INSERT or audit keys before a real commit returns.
    setup = monthly_target_setup
    service, _, _ = modules()
    access, request = setup.base.access(), create_data()
    ready, release = Event(), Event()
    pending: list[TargetMutationWitness] = []
    original = setup.base.engine.dialect.do_commit

    def commit(driver: Any) -> None:
        if _phase.get() == "writer":
            ready.set()
            if not release.wait(8):
                raise RuntimeError("Synthetic target commit gate timed out")
        original(driver)

    def write() -> MonthlyTargetResponse | TargetCleared:
        with observe_mutation(
            setup.base.engine, access=access, event_type="monthly_target.created"
        ) as witness:
            pending.append(witness)
            with Session(setup.base.engine) as session:
                body = service.create_monthly_target(
                    access=access, session=session, data=request
                )
        setup.reconcile(witness)
        return cast(MonthlyTargetResponse, body)

    before = snapshot_targets(setup.base.engine)
    with monkeypatch.context() as patch:
        patch.setattr(setup.base.engine.dialect, "do_commit", commit)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(phased, "writer", write)
            try:
                ensure(ready.wait(3) and not future.done() and len(pending) == 1)
                with pytest.raises(ValueError):
                    setup.reconcile(pending[0])
                with pytest.raises(ValueError):
                    setup.cleanup()
                ensure(not setup.targets and not setup.audits)
                ensure(snapshot_targets(setup.base.engine) == before)
            finally:
                release.set()
            body = future.result(timeout=12)
    ensure(UUID(body.model_dump(mode="json")["id"]) in setup.targets)
    ensure(len(setup.targets) == len(setup.audits) == 1)


@private_transaction_failures
def test_target_acknowledged_keys_do_not_follow_response_identifiers(
    monthly_target_setup: TargetSetup,
) -> None:
    # Bug caught: fixture cleanup deleting another actor's row from a bad receipt.
    setup = monthly_target_setup
    service, _, _ = modules()
    foreign = mutate(setup, "create", access=setup.base.access("b"))
    known = set(setup.targets)
    access = setup.base.access()
    with observe_mutation(
        setup.base.engine, access=access, event_type="monthly_target.created"
    ) as witness:
        with Session(setup.base.engine) as session:
            body = service.create_monthly_target(
                access=access, session=session, data=create_data()
            )
        receipt = body.model_dump(mode="json")
        receipt["id"] = foreign["id"]
    setup.reconcile(witness)
    acquired = setup.targets - known
    ensure(len(acquired) == 1 and UUID(receipt["id"]) not in acquired)
    ensure(UUID(read(setup)["target"]["id"]) in acquired)
    ensure(len(setup.audits) == 2)


@pytest.mark.parametrize("missing_right", ["target", "audit"])
@private_transaction_failures
def test_target_cleanup_refuses_unknown_keys_before_deleting_anything(
    monthly_target_setup: TargetSetup,
    missing_right: str,
) -> None:
    # Bug caught: cleanup deleting reachable rows without exact acknowledged keys.
    setup = monthly_target_setup
    mutate(setup, "create")
    targets, audits = set(setup.targets), set(setup.audits)
    before = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    try:
        if missing_right == "target":
            setup.targets.clear()
        else:
            setup.audits.clear()
        with pytest.raises(ValueError):
            setup.cleanup()
        ensure(snapshot_targets(setup.base.engine) == before)
        ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
    finally:
        # Restore only the exact keys acknowledged before the sensitivity check.
        setup.targets.update(targets)
        setup.audits.update(audits)


@pytest.mark.parametrize("phase", ["before_commit", "lost_ack"])
@private_transaction_failures
def test_target_lost_ack_preserves_uncertainty(
    monthly_target_setup: TargetSetup,
    phase: str,
) -> None:
    # Bug caught: retrying/adopting/deleting a write after lost acknowledgement.
    template = monthly_target_setup.base
    service, _, target = modules()
    with owned_database(template.engine) as engine:
        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            setup = TargetSetup(replace(template, scenario=scenario, pair=pair))
            access, request = setup.base.access(), create_data()
            predecessor = snapshot_aggregate_database(engine)
            original = engine.dialect.do_commit
            attempts = 0

            def commit(driver: Any) -> None:
                nonlocal attempts
                attempts += 1
                if phase == "lost_ack":
                    original(driver)
                raise RuntimeError("Synthetic monthly target acknowledgement failure")

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", commit)
                with observe_mutation(
                    engine, access=access, event_type="monthly_target.created"
                ) as witness:
                    with Session(engine) as session, pytest.raises(RuntimeError):
                        service.create_monthly_target(
                            access=access, session=session, data=request
                        )
                with pytest.raises(ValueError):
                    setup.reconcile(witness)
            ensure(attempts == 1 and not setup.targets and not setup.audits)
            with engine.connect() as observer:
                count = len(list(observer.execute(select(target))))
                audit_count = len(list(observer.execute(select(AuditEvent))))
            ensure(count == audit_count == (1 if phase == "lost_ack" else 0))
            after = snapshot_targets(engine)
            if phase == "lost_ack":
                with pytest.raises(ValueError):
                    setup.cleanup()
                ensure(snapshot_targets(engine) == after)
                ensure(
                    snapshot_aggregate_database(engine).rows[:7] == predecessor.rows[:7]
                )
            else:
                ensure(snapshot_aggregate_database(engine) == predecessor)
        finally:
            # Do not adopt uncertain rows; only the guarded disposable DB owns disposal.
            scenario._close()


@private_transaction_failures
def test_target_unique_create_and_scoped_locks(
    monthly_target_setup: TargetSetup,
) -> None:
    # Bug caught: missing pair uniqueness or a ledger-wide lock blocking unrelated rows.
    setup = monthly_target_setup
    _, contracts, _ = modules()
    access, foreign = setup.base.access(), setup.base.access("b")
    waiter_started = Event()
    waiter: list[int] = []

    def before(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _phase.get() == "waiter" and context.isinsert:
            table = getattr(
                getattr(context.compiled.statement, "table", None), "name", None
            )
            if table == "monthly_targets":
                waiter.append(connection.connection.driver_connection.info.backend_pid)
                waiter_started.set()

    event.listen(setup.base.engine, "before_cursor_execute", before)
    try:
        with cursor_gate(
            setup.base.engine, table_name="monthly_targets", phase="holder"
        ) as gate:
            ready, release, holders = gate
            with ThreadPoolExecutor(max_workers=3) as pool:
                first = pool.submit(
                    phased, "holder", mutate, setup, "create", access=access
                )
                try:
                    ensure(ready.wait(3))
                    second = pool.submit(
                        phased, "waiter", mutate, setup, "create", access=access
                    )
                    ensure(waiter_started.wait(3))
                    ensure(blocked(setup.base.engine, waiter[0], holders[0], second))
                    unrelated = pool.submit(mutate, setup, "create", access=foreign)
                    other = unrelated.result(timeout=3)
                finally:
                    release.set()
                created = first.result(timeout=12)
                with pytest.raises(contracts.MonthlyTargetConflict):
                    second.result(timeout=12)
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", before)
    ensure(len(setup.targets) == len(setup.audits) == 2)
    ensure(other["id"] != created["id"])
    ensure(read(setup)["target"] == created)


@pytest.mark.parametrize("mode", ["same_field", "disjoint", "noop"])
@private_transaction_failures
def test_target_waiting_patch_uses_latest_locked_state(
    monthly_target_setup: TargetSetup,
    mode: str,
) -> None:
    # Bug caught: merging stale pre-lock PATCH data or auditing a normalized no-op.
    setup = monthly_target_setup
    _, _, target = modules()
    key = UUID(mutate(setup, "create")["id"])
    foreign = mutate(setup, "create", access=setup.base.access("b"))
    other_pair = mutate(setup, "create", values={"month": "2026-10"})
    access = setup.base.access()
    ready, release, waiter_started = Event(), Event(), Event()
    pids: dict[str, int] = {}

    def before(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _phase.get() != "waiter" or getattr(context, "compiled", None) is None:
            return
        sql = str(context.compiled.statement)
        if "monthly_targets" in sql and "FOR UPDATE" in sql:
            pids["waiter"] = connection.connection.driver_connection.info.backend_pid
            waiter_started.set()

    def after(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if (
            _phase.get() != "holder"
            or ready.is_set()
            or getattr(context, "compiled", None) is None
        ):
            return
        sql = str(context.compiled.statement)
        if "monthly_targets" in sql and "FOR UPDATE" in sql:
            pids["holder"] = connection.connection.driver_connection.info.backend_pid
            ready.set()
            if not release.wait(8):
                raise RuntimeError("Synthetic monthly target lock gate timed out")

    event.listen(setup.base.engine, "before_cursor_execute", before)
    event.listen(setup.base.engine, "after_cursor_execute", after)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(
                phased,
                "holder",
                mutate,
                setup,
                "patch",
                access=access,
                target_id=key,
                values={"target_amount": "21.1234"},
            )
            try:
                ensure(ready.wait(3))
                values = (
                    {"notes": "Latest private note"}
                    if mode == "disjoint"
                    else {"target_amount": "21.1234" if mode == "noop" else "34.5678"}
                )
                second = pool.submit(
                    phased,
                    "waiter",
                    mutate,
                    setup,
                    "patch",
                    access=access,
                    target_id=key,
                    values=values,
                )
                ensure(waiter_started.wait(3))
                ensure(
                    blocked(setup.base.engine, pids["waiter"], pids["holder"], second)
                )
                # NOWAIT proves neither another ledger nor another pair is locked.
                with setup.base.engine.begin() as observer:
                    for other in (foreign, other_pair):
                        ensure(
                            observer.scalar(
                                select(target.id)
                                .where(target.id == UUID(other["id"]))
                                .with_for_update(nowait=True)
                            )
                            == UUID(other["id"])
                        )
            finally:
                release.set()
            first_body = first.result(timeout=12)
            second_body = second.result(timeout=12)
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", before)
        event.remove(setup.base.engine, "after_cursor_execute", after)
    current = read(setup)["target"]
    ensure(current == second_body)
    ensure(
        current["target_amount"] == ("34.5678" if mode == "same_field" else "21.1234")
    )
    ensure(
        current["notes"]
        == ("Latest private note" if mode == "disjoint" else "Private target note")
    )
    ensure(len(events(setup, key)) == (2 if mode == "noop" else 3))
    if mode == "noop":
        ensure(second_body["updated_at"] == first_body["updated_at"])


@pytest.mark.parametrize("first_operation", ["patch", "clear"])
@private_transaction_failures
def test_target_clear_recreate_rejects_old_uuid(
    monthly_target_setup: TargetSetup,
    first_operation: str,
) -> None:
    # Bug caught: an old UUID mutating a replacement or resurrecting a cleared row.
    setup = monthly_target_setup
    _, contracts, _ = modules()
    access = setup.base.access()
    key = UUID(mutate(setup, "create")["id"])
    second_operation = "clear" if first_operation == "patch" else "patch"
    waiter_started = Event()
    waiter: list[int] = []

    def before(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _phase.get() == "waiter" and "FOR UPDATE" in str(statement):
            waiter.append(connection.connection.driver_connection.info.backend_pid)
            waiter_started.set()

    event.listen(setup.base.engine, "before_cursor_execute", before)
    try:
        with cursor_gate(
            setup.base.engine, table_name="FOR UPDATE", phase="holder"
        ) as gate:
            ready, release, holders = gate
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(
                    phased,
                    "holder",
                    mutate,
                    setup,
                    first_operation,
                    access=access,
                    target_id=key,
                    values={"target_amount": "23.4567"},
                )
                try:
                    ensure(ready.wait(3))
                    second = pool.submit(
                        phased,
                        "waiter",
                        mutate,
                        setup,
                        second_operation,
                        access=access,
                        target_id=key,
                        values={"notes": "Later private note"},
                    )
                    ensure(waiter_started.wait(3))
                    ensure(blocked(setup.base.engine, waiter[0], holders[0], second))
                finally:
                    release.set()
                ensure(isinstance(first.result(timeout=12), dict))
                if first_operation == "clear":
                    with pytest.raises(contracts.MonthlyTargetNotFound):
                        second.result(timeout=12)
                else:
                    ensure(second.result(timeout=12) == {"cleared": True})
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", before)
    ensure(read(setup)["target"] is None)
    replacement = mutate(setup, "create")
    ensure(replacement["id"] != str(key))
    targets_before = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    for operation in ("patch", "clear"):
        with pytest.raises(contracts.MonthlyTargetNotFound):
            mutate(
                setup,
                operation,
                target_id=key,
                values={"target_amount": "99"},
            )
    ensure(snapshot_targets(setup.base.engine) == targets_before)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
    ensure(read(setup)["target"] == replacement)


@private_transaction_failures
def test_target_real_lock_timeout_rolls_back_without_audit(
    monthly_target_setup: TargetSetup,
) -> None:
    # Bug caught: missing local 5s timeout, retry, or partial/audited timeout writes.
    setup = monthly_target_setup
    service, contracts, target = modules()
    key = UUID(mutate(setup, "create")["id"])
    access = setup.base.access()
    before = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    started = Event()
    attempts = 0
    timed_out: list[bool] = []

    def before_lock(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        nonlocal attempts
        if _phase.get() == "waiter" and "FOR UPDATE" in str(statement):
            attempts += 1
            settings = connection.exec_driver_sql(
                "SELECT current_setting('lock_timeout'), "
                "current_setting('statement_timeout')"
            ).one()
            ensure(tuple(settings) == ("5s", "10s"))
            started.set()

    def database_error(context: Any) -> None:
        if _phase.get() == "waiter":
            timed_out.append(
                getattr(context.original_exception, "sqlstate", None) == "55P03"
            )

    def write() -> None:
        with Session(setup.base.engine) as session:
            service.update_monthly_target(
                access=access,
                session=session,
                target_id=key,
                data=contracts.MonthlyTargetPatch(target_amount="98.7654"),
            )

    with setup.base.engine.begin() as holder:
        holder.execute(select(target.id).where(target.id == key).with_for_update())
        event.listen(setup.base.engine, "before_cursor_execute", before_lock)
        event.listen(setup.base.engine, "handle_error", database_error)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(phased, "waiter", write)
                ensure(started.wait(3))
                with pytest.raises(contracts.MonthlyTargetUnavailable):
                    future.result(timeout=8)
        finally:
            event.remove(setup.base.engine, "before_cursor_execute", before_lock)
            event.remove(setup.base.engine, "handle_error", database_error)
    ensure(attempts == 1 and timed_out == [True])
    ensure(snapshot_targets(setup.base.engine) == before)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
