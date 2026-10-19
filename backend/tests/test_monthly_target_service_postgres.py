"""Service behavior through real authorization, PostgreSQL and commit boundaries."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from importlib import import_module
from threading import Event, get_ident
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from conftest import migration_config
from monthly_target_support import TargetSetup, observe_mutation, snapshot_targets
from psycopg.errors import AdminShutdown, UndefinedColumn
from sqlalchemy import create_engine, event, insert, select, text
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError
from sqlalchemy.orm import Session
from tenant_support import TenantScenario
from test_payment_method_schema_postgres import owned_database
from transaction_api_support import AggregateOwnership, snapshot_aggregate_database
from transaction_support import ensure, private_transaction_failures

from alembic import command
from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.models import AuditEvent, User
from app.monthly_targets.contracts import (
    MonthlyTargetResponse,
    TargetCleared,
    TargetSelectionResponse,
)

pytest_plugins = ["transaction_support", "monthly_target_support"]


def mutate(
    setup: TargetSetup,
    operation: str = "create",
    *,
    key: UUID | None = None,
    data: Any = None,
    access: LedgerAccess | None = None,
) -> MonthlyTargetResponse | TargetCleared:
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    authorized = access if access is not None else setup.base.access()
    event_type: Literal[
        "monthly_target.created", "monthly_target.updated", "monthly_target.cleared"
    ]
    if operation == "create":
        event_type = "monthly_target.created"
    elif operation == "patch":
        event_type = "monthly_target.updated"
    else:
        event_type = "monthly_target.cleared"
    witness = None
    try:
        with observe_mutation(
            setup.base.engine, access=authorized, target_id=key, event_type=event_type
        ) as witness:
            with Session(setup.base.engine) as session:
                if operation == "create":
                    result = service.create_monthly_target(
                        access=authorized,
                        session=session,
                        data=data
                        if data is not None
                        else api.MonthlyTargetCreate(
                            month="2026-09",
                            currency="USD",
                            target_amount="0",
                            notes="Fictional service note",
                        ),
                    )
                elif operation == "patch":
                    result = service.update_monthly_target(
                        access=authorized, session=session, target_id=key, data=data
                    )
                else:
                    result = service.clear_monthly_target(
                        access=authorized, session=session, target_id=key
                    )
    except BaseException:
        if witness is not None:
            try:
                setup.reconcile(witness)
            except ValueError:
                # A failed acknowledgement never grants deletion ownership.
                pass
        raise
    assert witness is not None
    setup.reconcile(witness)
    if not isinstance(result, (MonthlyTargetResponse, TargetCleared)):
        raise ValueError("Private service response must be a detached model")
    return result


def read(
    setup: TargetSetup,
    *,
    access: LedgerAccess | None = None,
    month: str = "2026-09",
    currency: str = "USD",
) -> TargetSelectionResponse:
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    authorized = access if access is not None else setup.base.access()
    with Session(setup.base.engine) as session:
        result = service.get_monthly_target(
            access=authorized,
            session=session,
            selection=api.TargetSelectionQuery(month=month, currency=currency),
        )
        ensure(not session.in_transaction())
    if not isinstance(result, TargetSelectionResponse):
        raise ValueError("Private service response must be a detached model")
    return result


def target_events(setup: TargetSetup, key: UUID) -> list[Any]:
    with setup.base.engine.connect() as connection:
        return list(
            connection.execute(
                select(AuditEvent)
                .where(AuditEvent.resource_id == key)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).mappings()
        )


@private_transaction_failures
def test_target_service_zero_absence_and_noop(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    before = snapshot_aggregate_database(setup.base.engine)
    ensure(
        (read(setup)).model_dump(mode="json")
        == {
            "month": "2026-09",
            "currency": "USD",
            "target": None,
        }
    )
    ensure(snapshot_aggregate_database(setup.base.engine) == before)
    saved = (mutate(setup)).model_dump(mode="json")
    key = UUID(saved["id"])
    ensure(
        saved["target_amount"] == "0.0000"
        and saved["notes"] == "Fictional service note"
    )
    ensure((read(setup)).model_dump(mode="json")["target"] == saved)
    stable_targets = snapshot_targets(setup.base.engine)
    events = snapshot_aggregate_database(setup.base.engine)
    same = (
        mutate(
            setup,
            "patch",
            key=key,
            data=api.MonthlyTargetPatch(
                target_amount="0.0000", notes="  Fictional service note  "
            ),
        )
    ).model_dump(mode="json")
    ensure(same == saved and snapshot_targets(setup.base.engine) == stable_targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == events)
    amount_only = (
        mutate(
            setup, "patch", key=key, data=api.MonthlyTargetPatch(target_amount="12.3")
        )
    ).model_dump(mode="json")
    ensure(
        amount_only["target_amount"] == "12.3000"
        and amount_only["notes"] == saved["notes"]
    )
    ensure(
        amount_only["created_at"] == saved["created_at"]
        and amount_only["updated_at"] > saved["updated_at"]
    )
    cleared_note = (
        mutate(setup, "patch", key=key, data=api.MonthlyTargetPatch(notes=None))
    ).model_dump(mode="json")
    ensure(cleared_note["notes"] is None and cleared_note["target_amount"] == "12.3000")
    stable_aggregate = snapshot_aggregate_database(setup.base.engine)
    blank = (
        mutate(setup, "patch", key=key, data=api.MonthlyTargetPatch(notes=" \n "))
    ).model_dump(mode="json")
    ensure(
        blank == cleared_note
        and snapshot_aggregate_database(setup.base.engine) == stable_aggregate
    )


@private_transaction_failures
def test_target_audit_atomicity_and_clear(monthly_target_setup: TargetSetup) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    before = snapshot_aggregate_database(setup.base.engine)
    saved = (mutate(setup)).model_dump(mode="json")
    key = UUID(saved["id"])
    mutate(setup, "patch", key=key, data=api.MonthlyTargetPatch(target_amount="1"))
    mutate(setup, "patch", key=key, data=api.MonthlyTargetPatch(target_amount="1.0000"))
    acknowledgement = (mutate(setup, "clear", key=key)).model_dump(mode="json")
    ensure(acknowledgement == {"cleared": True})
    events = target_events(setup, key)
    ensure(
        [row["event_type"] for row in events]
        == [
            "monthly_target.created",
            "monthly_target.updated",
            "monthly_target.cleared",
        ]
    )
    for row in events:
        ensure(
            row["ledger_id"] == setup.base.pair.a.ledger_id
            and row["user_id"] == setup.base.pair.a.user_id
        )
        ensure(row["resource_type"] == "monthly_target" and row["resource_id"] == key)
        ensure(isinstance(row["request_id"], str) and bool(row["request_id"]))
        ensure(
            row["metadata_json"] is None and row["created_at"].utcoffset() is not None
        )
    with setup.base.engine.connect() as connection:
        ensure(
            connection.scalar(
                text(
                    "SELECT count(*) FROM audit_events "
                    "WHERE resource_id=:id AND metadata_json IS NULL"
                ),
                {"id": key},
            )
            == 3
        )
    after = snapshot_aggregate_database(setup.base.engine)
    ensure(after.rows[:7] == before.rows[:7])
    ensure(
        tuple(row for row in after.rows[7] if row[0] not in setup.audits)
        == before.rows[7]
    )
    ensure((read(setup)).model_dump(mode="json")["target"] is None)
    with pytest.raises(api.MonthlyTargetNotFound):
        mutate(setup, "clear", key=key)
    ensure(snapshot_aggregate_database(setup.base.engine) == after)


@private_transaction_failures
def test_target_clear_recreate_rejects_old_uuid(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    old = UUID((mutate(setup)).model_dump(mode="json")["id"])
    mutate(setup, "clear", key=old)
    replacement = (mutate(setup)).model_dump(mode="json")
    ensure(UUID(replacement["id"]) != old)
    targets = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    with pytest.raises(api.MonthlyTargetNotFound):
        mutate(
            setup,
            "patch",
            key=old,
            data=api.MonthlyTargetPatch(notes="Fictional stale write"),
        )
    with pytest.raises(api.MonthlyTargetNotFound):
        mutate(setup, "clear", key=old)
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)
    ensure((read(setup)).model_dump(mode="json")["target"] == replacement)


@private_transaction_failures
def test_target_duplicate_create_is_conflict_without_audit_or_upsert(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    mutate(setup)
    targets = snapshot_targets(setup.base.engine)
    before = snapshot_aggregate_database(setup.base.engine)
    with pytest.raises(api.MonthlyTargetConflict):
        mutate(
            setup,
            data=api.MonthlyTargetCreate(
                month="2026-09",
                currency="USD",
                target_amount="99",
                notes="Fictional conflicting value",
            ),
        )
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@pytest.mark.parametrize("operation", ["get", "patch"])
@private_transaction_failures
def test_target_incompatible_stored_state_fails_without_repair(
    monthly_target_setup: TargetSetup, operation: str
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    key = UUID((mutate(setup)).model_dump(mode="json")["id"])
    with setup.base.engine.begin() as connection:
        connection.execute(
            text("UPDATE monthly_targets SET notes=:notes WHERE id=:id"),
            {"notes": "Fictional retained\ncontrol", "id": key},
        )
    targets = snapshot_targets(setup.base.engine)
    before = snapshot_aggregate_database(setup.base.engine)
    with pytest.raises(api.MonthlyTargetStateConflict):
        if operation == "get":
            read(setup)
        else:
            mutate(
                setup,
                "patch",
                key=key,
                data=api.MonthlyTargetPatch(target_amount="1"),
            )
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@private_transaction_failures
def test_target_unrelated_unique_violation_is_not_duplicate_conflict(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    access = setup.base.access()
    targets = snapshot_targets(setup.base.engine)
    before = snapshot_aggregate_database(setup.base.engine)
    reached = [False]

    def fail_audit(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if not reached[0] and statement.lstrip().lower().startswith(
            "insert into audit_events"
        ):
            reached[0] = True
            connection.execute(
                insert(User).values(
                    id=setup.base.pair.a.user_id,
                    auth_subject="fictional-unrelated-unique-failure",
                )
            )

    event.listen(setup.base.engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(DBAPIError) as caught:
            mutate(setup, access=access)
        ensure(getattr(caught.value.orig, "sqlstate", None) == "23505")
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", fail_audit)
    ensure(reached == [True])
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@pytest.mark.parametrize("case", ["unavailable", "programming"])
@private_transaction_failures
def test_target_database_failure_mapping_is_narrow(
    monthly_target_setup: TargetSetup, case: str
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    access = setup.base.access()
    targets = snapshot_targets(setup.base.engine)
    before = snapshot_aggregate_database(setup.base.engine)

    def failure(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.lstrip().lower().startswith("insert into monthly_targets"):
            if case == "unavailable":
                raise OperationalError(
                    "Fictional private SQL", {}, AdminShutdown("Fictional outage")
                )
            raise ProgrammingError(
                "Fictional private SQL", {}, UndefinedColumn("Fictional defect")
            )

    event.listen(setup.base.engine, "before_cursor_execute", failure)
    try:
        expected = (
            api.MonthlyTargetUnavailable if case == "unavailable" else ProgrammingError
        )
        with pytest.raises(expected):
            mutate(setup, access=access)
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", failure)
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@private_transaction_failures
def test_target_service_viewer_reads_editor_writes_and_checks_role_first(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    shared = setup.base.pair.shared_ledger_id
    ensure(shared is not None)
    assert shared is not None
    editor = setup.base.access("a", ledger_id=shared)
    viewer = setup.base.access("b", ledger_id=shared)
    ensure(editor.role == "editor" and viewer.role == "viewer")
    saved = (mutate(setup, access=editor)).model_dump(mode="json")
    key = UUID(saved["id"])
    ensure((read(setup, access=viewer)).model_dump(mode="json")["target"] == saved)
    before = snapshot_aggregate_database(setup.base.engine)
    targets = snapshot_targets(setup.base.engine)
    checkouts = [0]

    def checkout(driver: Any, record: Any, proxy: Any) -> None:
        checkouts[0] += 1

    event.listen(setup.base.engine, "checkout", checkout)
    try:
        with Session(setup.base.engine) as session:
            operations: tuple[Callable[[], object], ...] = (
                lambda: service.create_monthly_target(
                    access=viewer,
                    session=session,
                    data=api.MonthlyTargetCreate(
                        month="2026-10", currency="USD", target_amount="0"
                    ),
                ),
                lambda: service.update_monthly_target(
                    access=viewer,
                    session=session,
                    target_id=key,
                    data=api.MonthlyTargetPatch(notes=None),
                ),
                lambda: service.clear_monthly_target(
                    access=viewer, session=session, target_id=key
                ),
            )
            for operation in operations:
                with pytest.raises(InsufficientLedgerRole):
                    operation()
        ensure(checkouts == [0])
    finally:
        event.remove(setup.base.engine, "checkout", checkout)
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)
    ensure(target_events(setup, key)[0]["user_id"] == editor.user_id)
    mutate(
        setup,
        "patch",
        key=key,
        access=editor,
        data=api.MonthlyTargetPatch(notes=None),
    )
    mutate(setup, "clear", key=key, access=editor)
    ensure(all(row["user_id"] == editor.user_id for row in target_events(setup, key)))


@private_transaction_failures
def test_target_service_scopes_selected_query_and_item_mutations(
    monthly_target_setup: TargetSetup,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    own = (mutate(setup)).model_dump(mode="json")
    foreign_access = setup.base.access("b")
    foreign = (mutate(setup, access=foreign_access)).model_dump(mode="json")
    for data in (
        api.MonthlyTargetCreate(month="2026-10", currency="USD", target_amount="1"),
        api.MonthlyTargetCreate(month="2026-09", currency="EUR", target_amount="2"),
    ):
        mutate(setup, data=data)
    access = setup.base.access()
    selections = [0]
    scoped = [True]

    def observed(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        lower = statement.lower()
        if lower.lstrip().startswith("select") and "from monthly_targets" in lower:
            selections[0] += 1
            where = lower.partition("where")[2]
            scoped[0] = scoped[0] and all(
                "monthly_targets." + field + " =" in where
                for field in ("ledger_id", "month", "currency")
            )
            scoped[0] = (
                scoped[0]
                and isinstance(parameters, dict)
                and access.ledger_id in parameters.values()
                and date(2026, 9, 1) in parameters.values()
                and "USD" in parameters.values()
            )

    event.listen(setup.base.engine, "before_cursor_execute", observed)
    try:
        ensure(
            (read(setup, access=access)).model_dump(mode="json")
            == {
                "month": "2026-09",
                "currency": "USD",
                "target": own,
            }
        )
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", observed)
    ensure(selections == [1] and scoped == [True])
    targets = snapshot_targets(setup.base.engine)
    predecessor = snapshot_aggregate_database(setup.base.engine)
    for key in (UUID(foreign["id"]), uuid4()):
        with pytest.raises(api.MonthlyTargetNotFound):
            mutate(setup, "patch", key=key, data=api.MonthlyTargetPatch(notes=None))
        with pytest.raises(api.MonthlyTargetNotFound):
            mutate(setup, "clear", key=key)
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == predecessor)

    mutations = [0]

    def written(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        lower = statement.lower()
        if lower.lstrip().startswith(
            ("update monthly_targets", "delete from monthly_targets")
        ):
            mutations[0] += 1
            where = lower.partition("where")[2]
            scoped[0] = scoped[0] and all(
                "monthly_targets." + field + " =" in where
                for field in ("ledger_id", "id")
            )
            scoped[0] = (
                scoped[0]
                and isinstance(parameters, dict)
                and access.ledger_id in parameters.values()
                and UUID(own["id"]) in parameters.values()
            )

    event.listen(setup.base.engine, "before_cursor_execute", written)
    try:
        mutate(
            setup,
            "patch",
            key=UUID(own["id"]),
            access=access,
            data=api.MonthlyTargetPatch(notes=None),
        )
        mutate(setup, "clear", key=UUID(own["id"]), access=access)
    finally:
        event.remove(setup.base.engine, "before_cursor_execute", written)
    ensure(mutations == [2] and scoped == [True])


@pytest.mark.parametrize("operation", ["get", "create", "patch", "clear"])
@private_transaction_failures
def test_target_service_owns_one_root_with_local_postgres_settings(
    monthly_target_setup: TargetSetup, operation: str
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    key = (
        UUID((mutate(setup)).model_dump(mode="json")["id"])
        if operation in {"patch", "clear"}
        else None
    )
    access = setup.base.access()
    observed: list[tuple[Any, ...]] = []
    roots: set[tuple[int, int, int]] = set()
    checking = [False]

    def capture(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if checking[0] or "monthly_targets" not in statement.lower():
            return
        checking[0] = True
        try:
            observed.append(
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
            roots.add(
                (
                    id(connection),
                    id(connection.get_transaction()),
                    id(connection.connection.driver_connection),
                )
            )
            ensure(not connection.in_nested_transaction())
            ensure(not connection.connection.driver_connection.autocommit)
        finally:
            checking[0] = False

    if operation == "get":
        event.listen(setup.base.engine, "before_cursor_execute", capture)
        try:
            read(setup, access=access)
        finally:
            event.remove(setup.base.engine, "before_cursor_execute", capture)
    else:
        service = import_module("app.monthly_targets.service")
        event_type: Literal[
            "monthly_target.created", "monthly_target.updated", "monthly_target.cleared"
        ]
        if operation == "create":
            event_type = "monthly_target.created"
        elif operation == "patch":
            event_type = "monthly_target.updated"
        else:
            event_type = "monthly_target.cleared"
        with observe_mutation(
            setup.base.engine, access=access, target_id=key, event_type=event_type
        ) as witness:
            event.listen(setup.base.engine, "before_cursor_execute", capture)
            try:
                with Session(setup.base.engine) as session:
                    if operation == "create":
                        service.create_monthly_target(
                            access=access,
                            session=session,
                            data=api.MonthlyTargetCreate(
                                month="2026-09", currency="USD", target_amount="0"
                            ),
                        )
                    elif operation == "patch":
                        service.update_monthly_target(
                            access=access,
                            session=session,
                            target_id=key,
                            data=api.MonthlyTargetPatch(notes=None),
                        )
                    else:
                        service.clear_monthly_target(
                            access=access, session=session, target_id=key
                        )
                    ensure(not session.in_transaction())
            finally:
                event.remove(setup.base.engine, "before_cursor_execute", capture)
        setup.reconcile(witness)
    expected = (
        "read committed",
        "on" if operation == "get" else "off",
        "UTC",
        "5s",
        "10s",
    )
    ensure(
        bool(observed)
        and all(value == expected for value in observed)
        and len(roots) == 1
    )
    with setup.base.engine.connect() as connection:
        ensure(connection.scalar(text("SHOW lock_timeout")) == "0")
        ensure(connection.scalar(text("SHOW statement_timeout")) == "0")


@pytest.mark.parametrize(
    "case",
    ["new", "dirty", "deleted", "active", "failed", "bound_active", "autocommit"],
)
@pytest.mark.parametrize("operation", ["get", "create", "patch", "clear"])
@private_transaction_failures
def test_target_service_rejects_unclean_owner_without_repair(
    monthly_target_setup: TargetSetup, case: str, operation: str
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    access = setup.base.access()
    before = snapshot_aggregate_database(setup.base.engine)
    targets = snapshot_targets(setup.base.engine)

    def invoke(session: Session) -> None:
        with pytest.raises(ValueError):
            if operation == "get":
                service.get_monthly_target(
                    access=access,
                    session=session,
                    selection=api.TargetSelectionQuery(month="2026-09", currency="USD"),
                )
            elif operation == "create":
                service.create_monthly_target(
                    access=access,
                    session=session,
                    data=api.MonthlyTargetCreate(
                        month="2026-09", currency="USD", target_amount="0"
                    ),
                )
            elif operation == "patch":
                service.update_monthly_target(
                    access=access,
                    session=session,
                    target_id=uuid4(),
                    data=api.MonthlyTargetPatch(notes=None),
                )
            else:
                service.clear_monthly_target(
                    access=access, session=session, target_id=uuid4()
                )

    if case == "autocommit":
        engine = create_engine(setup.base.engine.url, isolation_level="AUTOCOMMIT")
        try:
            with Session(engine) as session:
                invoke(session)
        finally:
            engine.dispose()
    elif case == "bound_active":
        with (
            setup.base.engine.connect() as connection,
            connection.begin(),
            Session(connection) as session,
        ):
            connection_root = connection.get_transaction()
            invoke(session)
            ensure(
                connection.get_transaction() is connection_root
                and connection_root is not None
                and connection_root.is_active
            )
    else:
        with Session(setup.base.engine) as session:
            if case == "new":
                pending = User(auth_subject="fictional-uncommitted-target-user")
                session.add(pending)
                invoke(session)
                ensure(pending in session.new)
            elif case in {"dirty", "deleted"}:
                user = session.get(User, setup.base.pair.a.user_id)
                ensure(user is not None)
                assert user is not None
                session.commit()
                if case == "dirty":
                    user.display_name = "Fictional pending change"
                else:
                    session.delete(user)
                invoke(session)
                ensure(user in (session.dirty if case == "dirty" else session.deleted))
            elif case == "active":
                with session.begin():
                    root = session.get_transaction()
                    invoke(session)
                    ensure(
                        session.get_transaction() is root
                        and root is not None
                        and root.is_active
                    )
            else:
                with pytest.raises(DBAPIError):
                    session.execute(
                        insert(User).values(
                            id=setup.base.pair.a.user_id,
                            auth_subject="fictional-duplicate-target-user",
                        )
                    )
                root = session.get_transaction()
                invoke(session)
                ensure(session.get_transaction() is root)
                with pytest.raises(DBAPIError):
                    session.execute(text("SELECT 1"))
            session.rollback()
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@pytest.mark.parametrize("operation", ["get", "create", "patch"])
@private_transaction_failures
def test_target_service_revalidates_untrusted_dto_before_checkout(
    monthly_target_setup: TargetSetup, operation: str
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    access = setup.base.access()
    checkouts = [0]

    def checkout(driver: Any, record: Any, proxy: Any) -> None:
        checkouts[0] += 1

    event.listen(setup.base.engine, "checkout", checkout)
    try:
        with (
            Session(setup.base.engine) as session,
            pytest.raises(api.InvalidMonthlyTargetRequest),
        ):
            if operation == "get":
                service.get_monthly_target(
                    access=access,
                    session=session,
                    selection=api.TargetSelectionQuery.model_construct(
                        month="invalid", currency="USD"
                    ),
                )
            elif operation == "create":
                service.create_monthly_target(
                    access=access,
                    session=session,
                    data=api.MonthlyTargetCreate.model_construct(
                        month="2026-09",
                        currency="USD",
                        target_amount="1.00000",
                        notes=None,
                    ),
                )
            else:
                service.update_monthly_target(
                    access=access,
                    session=session,
                    target_id=uuid4(),
                    data=api.MonthlyTargetPatch.model_construct(target_amount=None),
                )
        ensure(checkouts == [0])
    finally:
        event.remove(setup.base.engine, "checkout", checkout)


@pytest.mark.parametrize("operation", ["create", "patch", "clear"])
@pytest.mark.parametrize("failure", ["audit", "materialization", "commit"])
@private_transaction_failures
def test_target_failures_roll_back_reference_and_audit(
    monthly_target_setup: TargetSetup,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    failure: str,
) -> None:
    setup = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    key = (
        UUID((mutate(setup)).model_dump(mode="json")["id"])
        if operation != "create"
        else None
    )
    access = setup.base.access()
    before = snapshot_aggregate_database(setup.base.engine)
    targets = snapshot_targets(setup.base.engine)
    reached = [False]

    def fail_audit(
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.lstrip().lower().startswith("insert into audit_events"):
            reached[0] = True
            raise RuntimeError("Fictional audit failure")

    def fail_materialization(self: Any, *args: Any, **kwargs: Any) -> str:
        reached[0] = True
        raise RuntimeError("Fictional materialization failure")

    def fail_commit(driver: Any) -> None:
        reached[0] = True
        raise RuntimeError("Fictional pre-commit failure")

    if failure == "audit":
        event.listen(setup.base.engine, "before_cursor_execute", fail_audit)
    elif failure == "materialization":
        monkeypatch.setattr(
            api.TargetCleared if operation == "clear" else api.MonthlyTargetResponse,
            "__init__" if operation == "clear" else "model_validate",
            fail_materialization,
        )
    else:
        monkeypatch.setattr(setup.base.engine.dialect, "do_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError):
            mutate(
                setup,
                operation,
                key=key,
                access=access,
                data=(
                    api.MonthlyTargetPatch(notes=None) if operation == "patch" else None
                ),
            )
    finally:
        if failure == "audit":
            event.remove(setup.base.engine, "before_cursor_execute", fail_audit)
        monkeypatch.undo()
    ensure(reached == [True])
    ensure(snapshot_targets(setup.base.engine) == targets)
    ensure(snapshot_aggregate_database(setup.base.engine) == before)


@private_transaction_failures
def test_target_response_waits_for_acknowledged_commit(
    monthly_target_setup: TargetSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = monthly_target_setup
    access = setup.base.access()
    before = snapshot_aggregate_database(setup.base.engine)
    targets = snapshot_targets(setup.base.engine)
    entered, release = Event(), Event()
    original = setup.base.engine.dialect.do_commit
    worker_thread: list[int | None] = [None]

    def gate(driver: Any) -> None:
        if get_ident() != worker_thread[0]:
            original(driver)
            return
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Fictional commit gate timeout")
        original(driver)

    def save() -> MonthlyTargetResponse | TargetCleared:
        worker_thread[0] = get_ident()
        return mutate(setup, access=access)

    monkeypatch.setattr(setup.base.engine.dialect, "do_commit", gate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(save)
        try:
            ensure(entered.wait(5) and not future.done())
            ensure(snapshot_targets(setup.base.engine) == targets)
            ensure(snapshot_aggregate_database(setup.base.engine) == before)
        finally:
            release.set()
        result = future.result(timeout=15)
    ensure(
        isinstance(result, MonthlyTargetResponse)
        and len(setup.targets) == 1
        and len(setup.audits) == 1
    )


@pytest.mark.parametrize("phase", ["before_commit", "lost_ack"])
@private_transaction_failures
def test_target_lost_ack_preserves_uncertainty(
    monthly_target_setup: TargetSetup, phase: str
) -> None:
    template = monthly_target_setup
    api = import_module("app.monthly_targets.contracts")
    service = import_module("app.monthly_targets.service")
    # Unknown rows stay exclusively inside this operation-owned disposable DB.
    with owned_database(template.base.engine) as engine:
        command.upgrade(migration_config(engine), "head")
        scenario = TenantScenario(engine)
        try:
            pair = scenario.commit_pair()
            base = replace(
                template.base,
                scenario=scenario,
                pair=pair,
                ownership=AggregateOwnership(scenario),
            )
            setup = TargetSetup(base=base, targets=set(), audits=set())
            access = base.access()
            predecessor = snapshot_aggregate_database(engine)
            targets = snapshot_targets(engine)
            original = engine.dialect.do_commit

            def fail_commit(driver: Any) -> None:
                if phase == "lost_ack":
                    original(driver)
                raise RuntimeError("Fictional lost acknowledgement")

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(engine.dialect, "do_commit", fail_commit)
                with observe_mutation(
                    engine, access=access, event_type="monthly_target.created"
                ) as witness:
                    with Session(engine) as session, pytest.raises(RuntimeError):
                        service.create_monthly_target(
                            access=access,
                            session=session,
                            data=api.MonthlyTargetCreate(
                                month="2026-09", currency="USD", target_amount="0"
                            ),
                        )
                with pytest.raises(ValueError) as refused:
                    setup.reconcile(witness)
                ensure(str(refused.value) == "Unverified monthly target operation.")
            ensure(not setup.targets and not setup.audits)
            after = snapshot_aggregate_database(engine)
            ensure(after.rows[:7] == predecessor.rows[:7])
            if phase == "before_commit":
                ensure(after == predecessor and snapshot_targets(engine) == targets)
            else:
                ensure(len(after.rows[7]) == len(predecessor.rows[7]) + 1)
                with engine.connect() as observer:
                    ensure(
                        observer.scalar(text("SELECT count(*) FROM monthly_targets"))
                        == 1
                    )
                ensure(not setup.targets and not setup.audits)
                ensure(snapshot_aggregate_database(engine) == after)
        finally:
            scenario._close()
