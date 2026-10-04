import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from importlib import import_module
from types import ModuleType
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, delete, event, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, require_ledger_access
from app.models import Category, User


@pytest.fixture
def category_service() -> ModuleType:
    return import_module("app.category_service")


@pytest.fixture
def service_setup(
    tenant_scenario: Callable[[], AbstractContextManager[TenantScenario]],
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    token_for: Callable[..., str],
) -> Iterator[tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]]]:
    with tenant_scenario() as scenario, tenant_client() as client:
        pair = scenario.commit_pair(shared_roles=("editor", "viewer"))

        def access(subject: str, ledger_id: UUID) -> LedgerAccess:
            assert isinstance(client.app, FastAPI) and client.portal is not None
            identity = client.portal.call(
                client.app.state.identity_verifier.verify, token_for(subject=subject)
            )
            with Session(scenario.engine) as session:
                return require_ledger_access(
                    identity=identity,
                    ledger_id=ledger_id,
                    minimum_role="viewer",
                    session=session,
                    trusted_issuer=identity.issuer,
                )

        yield scenario, pair, access


def observe(engine: Engine) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(select(Category).order_by(Category.id)).all())


def test_sql_order_and_mixed_unique_patch_rollback(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
) -> None:
    contracts = import_module("app.category_contracts")
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with scenario.engine.begin() as connection:
        rows = [
            scenario.insert_category(
                connection,
                ledger_id=access.ledger_id,
                name=name,
                direction_scope="both",
                is_active=active,
                sort_order=order,
            )
            for name, active, order in [
                ("Zulu", True, 0),
                ("alpha", True, 0),
                ("Early", True, -1),
                ("Inactive", False, -99),
            ]
        ]
        scenario.insert_category(
            connection,
            ledger_id=pair.b.ledger_id,
            name="Private foreign sentinel",
            direction_scope="both",
            sort_order=-100,
        )
    with Session(scenario.engine) as session:
        result = json.loads(
            category_service.list_categories(
                access=access, session=session, status="all"
            )
        )
        assert [row["id"] for row in result["categories"]] == [
            str(rows[i]) for i in (2, 1, 0, 3)
        ], "Lists must contain exactly the authorized rows in SQL order"
        before = observe(scenario.engine)
        with pytest.raises(category_service.CategoryNameConflict):
            category_service.update_category(
                access=access,
                session=session,
                category_id=rows[0],
                data=contracts.CategoryPatch(
                    name="ALPHA", sort_order=900, is_active=False
                ),
            )
        assert observe(scenario.engine) == before


@pytest.mark.parametrize(
    "phase",
    ["pool", "acquisition", "unclassified_operation", "programming", "integrity"],
)
def test_availability_classification_is_narrow(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    phase: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import OperationalError, ProgrammingError, TimeoutError

    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    error: Exception
    if phase == "pool":
        error = TimeoutError("synthetic-private-sentinel")
    elif phase in {"acquisition", "unclassified_operation"}:
        error = OperationalError(
            None, None, psycopg.OperationalError("synthetic-private-sentinel")
        )
    elif phase == "programming":
        error = ProgrammingError(
            None, None, psycopg.ProgrammingError("synthetic-private-sentinel")
        )
    else:
        error = IntegrityError(
            None, None, psycopg.IntegrityError("synthetic-private-sentinel")
        )

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(
            Session if phase in {"pool", "acquisition"} else Connection,
            "connection" if phase in {"pool", "acquisition"} else "execute",
            fail,
        )
        with (
            Session(scenario.engine) as session,
            pytest.raises(
                category_service.CategoryUnavailable
                if phase in {"pool", "acquisition"}
                else type(error)
            ),
        ):
            category_service.list_categories(
                access=access, session=session, status="all"
            )


def test_service_lifecycle_scope_system_and_noops(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
) -> None:
    contracts = import_module("app.category_contracts")
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with scenario.engine.begin() as connection:
        system = scenario.insert_category(
            connection,
            ledger_id=pair.a.ledger_id,
            name="Unclassified",
            direction_scope="both",
            is_system=True,
        )
        foreign = scenario.insert_category(
            connection,
            ledger_id=pair.b.ledger_id,
            name="Private B",
            direction_scope="both",
        )
    with Session(scenario.engine) as session:
        body = category_service.create_category(
            access=access,
            session=session,
            data=contracts.CategoryCreate(name=" Food ", direction_scope="outflow"),
        )
        item = json.loads(body)
        key = UUID(item["id"])
        try:
            assert (
                item["name"] == "Food" and item["is_active"] and not item["is_system"]
            )
            assert set(item) == {
                "id",
                "name",
                "direction_scope",
                "is_active",
                "is_system",
                "sort_order",
                "created_at",
                "updated_at",
            }
            assert item["created_at"].endswith("Z") and item["updated_at"].endswith("Z")
            assert (
                category_service.update_category(
                    access=access,
                    session=session,
                    category_id=key,
                    data=contracts.CategoryPatch(sort_order=0),
                )
                == body
            )
            changed = json.loads(
                category_service.update_category(
                    access=access,
                    session=session,
                    category_id=key,
                    data=contracts.CategoryPatch(name="FOOD", is_active=False),
                )
            )
            assert (
                changed["sort_order"] == 0
                and changed["created_at"] == item["created_at"]
            )
            assert changed["updated_at"] != item["updated_at"]
            before = observe(scenario.engine)
            category_service.deactivate_category(
                access=access, session=session, category_id=key
            )
            assert observe(scenario.engine) == before
            for target in (foreign, uuid4()):
                for operation in ("update_category", "deactivate_category"):
                    kwargs = (
                        {"data": contracts.CategoryPatch(name="Intrusion")}
                        if operation == "update_category"
                        else {}
                    )
                    with pytest.raises(category_service.CategoryNotFound):
                        getattr(category_service, operation)(
                            access=access, session=session, category_id=target, **kwargs
                        )
            for operation in ("update_category", "deactivate_category"):
                kwargs = (
                    {"data": contracts.CategoryPatch(sort_order=0)}
                    if operation == "update_category"
                    else {}
                )
                with pytest.raises(category_service.SystemCategoryImmutable):
                    getattr(category_service, operation)(
                        access=access, session=session, category_id=system, **kwargs
                    )
            for name in ("food", "UNCLASSIFIED"):
                with pytest.raises(category_service.CategoryNameConflict):
                    category_service.create_category(
                        access=access,
                        session=session,
                        data=contracts.CategoryCreate(
                            name=name, direction_scope="inflow"
                        ),
                    )
            assert observe(scenario.engine) == before
            assert [
                row["id"]
                for row in json.loads(
                    category_service.list_categories(
                        access=access, session=session, status="active"
                    )
                )["categories"]
            ] == [str(system)]
            assert [
                row["id"]
                for row in json.loads(
                    category_service.list_categories(
                        access=access, session=session, status="inactive"
                    )
                )["categories"]
            ] == [str(key)]
            assert (
                len(
                    json.loads(
                        category_service.list_categories(
                            access=access, session=session, status="all"
                        )
                    )["categories"]
                )
                == 2
            )
        finally:
            with scenario.engine.begin() as connection:
                connection.execute(
                    delete(Category).where(
                        Category.id == key, Category.ledger_id == access.ledger_id
                    )
                )


@pytest.mark.parametrize("role", ["owner", "editor", "viewer"])
def test_minimum_roles_and_settings(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    role: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import update

    from app.models import LedgerMembership

    contracts = import_module("app.category_contracts")
    scenario, pair, resolve = service_setup
    with scenario.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.user_id == pair.a.user_id,
                LedgerMembership.ledger_id == pair.a.ledger_id,
            )
            .values(role=role)
        )
    access = resolve(pair.a.subject, pair.a.ledger_id)
    modes: list[str] = []

    def settings(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith(("SELECT categories", "INSERT INTO categories")):
            row = connection.exec_driver_sql(
                "SELECT current_setting('transaction_isolation'), "
                "current_setting('transaction_read_only'), "
                "current_setting('TimeZone'), current_setting('lock_timeout'), "
                "current_setting('statement_timeout')"
            ).one()
            assert row[0] == "read committed" and tuple(row[2:]) == ("UTC", "5s", "10s")
            modes.append(row[1])

    event.listen(scenario.engine, "before_cursor_execute", settings)
    try:
        with Session(scenario.engine) as session:
            category_service.list_categories(
                access=access, session=session, status="all"
            )
            assert modes == ["on"]
            if role == "viewer":
                for operation, kwargs in (
                    (
                        "create_category",
                        {
                            "data": contracts.CategoryCreate(
                                name="New", direction_scope="both"
                            )
                        },
                    ),
                    (
                        "update_category",
                        {
                            "category_id": uuid4(),
                            "data": contracts.CategoryPatch(is_active=False),
                        },
                    ),
                    ("deactivate_category", {"category_id": uuid4()}),
                ):
                    with pytest.raises(InsufficientLedgerRole):
                        getattr(category_service, operation)(
                            access=access, session=session, **kwargs
                        )
                assert modes == ["on"]
            else:
                body = category_service.create_category(
                    access=access,
                    session=session,
                    data=contracts.CategoryCreate(name="New", direction_scope="both"),
                )
                assert modes[-1] == "off"
                with scenario.engine.begin() as connection:
                    connection.execute(
                        delete(Category).where(
                            Category.id == UUID(json.loads(body)["id"])
                        )
                    )
        with scenario.engine.connect() as connection:
            assert connection.exec_driver_sql("SHOW lock_timeout").scalar_one() == "0"
            assert (
                connection.exec_driver_sql("SHOW statement_timeout").scalar_one() == "0"
            )
            assert (
                connection.exec_driver_sql("SHOW transaction_read_only").scalar_one()
                == "off"
            )
    finally:
        event.remove(scenario.engine, "before_cursor_execute", settings)


@pytest.mark.parametrize("state", ["active", "pending", "failed", "bound"])
def test_invalid_caller_session_is_untouched(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    state: str,
) -> None:
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with (
        scenario.engine.connect() as connection,
        Session(connection if state == "bound" else scenario.engine) as session,
    ):
        if state == "bound":
            connection.begin()
        elif state == "pending":
            session.add(User(auth_subject="pending-only"))
        else:
            session.begin()
            if state == "failed":
                session.add(User(id=pair.a.user_id, auth_subject="duplicate"))
                with pytest.raises(IntegrityError):
                    session.flush()
        transaction, pending = session.get_transaction(), set(session.new)
        with pytest.raises(ValueError):
            category_service.list_categories(
                access=access, session=session, status="all"
            )
        assert session.get_transaction() is transaction and set(session.new) == pending
        if state == "bound":
            assert connection.in_transaction()


@pytest.mark.parametrize(
    "phase", ["insert", "update", "json", "before_commit", "after_commit"]
)
def test_mutation_failures_do_not_escape(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    phase: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contracts = import_module("app.category_contracts")
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with scenario.engine.begin() as connection:
        key = scenario.insert_category(
            connection,
            ledger_id=access.ledger_id,
            name="Existing",
            direction_scope="both",
        )
    before = observe(scenario.engine)
    real_execute, real_commit = Connection.execute, scenario.engine.dialect.do_commit

    def execute(
        connection: Connection, statement: Any, *args: Any, **kwargs: Any
    ) -> Any:
        result = real_execute(connection, statement, *args, **kwargs)
        if (
            phase == "insert" and str(statement).startswith("INSERT INTO categories")
        ) or (phase == "update" and str(statement).startswith("UPDATE categories")):
            raise RuntimeError("synthetic-private-sentinel")
        return result

    def commit(connection: Any) -> None:
        if phase == "after_commit":
            real_commit(connection)
            raise DBAPIError(
                None,
                None,
                psycopg.OperationalError("synthetic-private-sentinel"),
                connection_invalidated=True,
            )
        raise RuntimeError("synthetic-private-sentinel")

    def serialization(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("synthetic-private-sentinel")

    with monkeypatch.context() as patch, Session(scenario.engine) as session:
        patch.setattr(Connection, "execute", execute)
        if phase in {"before_commit", "after_commit"}:
            patch.setattr(scenario.engine.dialect, "do_commit", commit)
        if phase == "json":
            patch.setattr(contracts.CategoryResponse, "model_dump_json", serialization)
        with pytest.raises(
            category_service.CategoryUnavailable
            if phase == "after_commit"
            else RuntimeError
        ):
            if phase == "update":
                category_service.update_category(
                    access=access,
                    session=session,
                    category_id=key,
                    data=contracts.CategoryPatch(name="Changed", is_active=False),
                )
            else:
                category_service.create_category(
                    access=access,
                    session=session,
                    data=contracts.CategoryCreate(
                        name="Attempt", direction_scope="both"
                    ),
                )
    after = observe(scenario.engine)
    if phase == "after_commit":
        assert len(after) == len(before) + 1
        with scenario.engine.begin() as connection:
            connection.execute(
                delete(Category).where(
                    Category.ledger_id == access.ledger_id, Category.name == "Attempt"
                )
            )
    else:
        assert after == before


def test_prepared_result_waits_for_actual_commit(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contracts = import_module("app.category_contracts")
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    prepared, entered, release = threading.Event(), threading.Event(), threading.Event()
    real_json, real_commit = (
        contracts.CategoryResponse.model_dump_json,
        scenario.engine.dialect.do_commit,
    )

    def serialize(*args: Any, **kwargs: Any) -> str:
        result: str = real_json(*args, **kwargs)
        prepared.set()
        return result

    def commit(connection: Any) -> None:
        assert prepared.is_set()
        entered.set()
        assert release.wait(5)
        real_commit(connection)

    def operation() -> bytes:
        with Session(scenario.engine) as session:
            result: bytes = category_service.create_category(
                access=access,
                session=session,
                data=contracts.CategoryCreate(name="Gated", direction_scope="both"),
            )
            return result

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as workers:
        patch.setattr(contracts.CategoryResponse, "model_dump_json", serialize)
        patch.setattr(scenario.engine.dialect, "do_commit", commit)
        future = workers.submit(operation)
        try:
            assert entered.wait(5) and not future.done()
            assert not observe(scenario.engine)
        finally:
            release.set()
        body = future.result(timeout=5)
    with scenario.engine.begin() as connection:
        connection.execute(
            delete(Category).where(Category.id == UUID(json.loads(body)["id"]))
        )
