import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import Connection, Engine, delete, event, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario
from test_category_http import assert_ordered_category_ids

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess, require_ledger_access
from app.categories.contracts import CategoryResponse
from app.models import Category, User


@pytest.fixture
def category_service() -> ModuleType:
    return import_module("app.categories.service")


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


def assert_category_state_unchanged(engine: Engine, before: list[Any]) -> None:
    __tracebackhide__ = True
    if observe(engine) != before:
        raise AssertionError("Independently observed category state changed") from None


def test_sql_order_and_mixed_unique_patch_rollback(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
) -> None:
    contracts = import_module("app.categories.contracts")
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
        result = (
            category_service.list_categories(
                access=access, session=session, status="all"
            )
        ).model_dump(mode="json")
        assert_ordered_category_ids(
            (row["id"] for row in result["categories"]),
            expected=[rows[i] for i in (2, 1, 0, 3)],
        )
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
        assert_category_state_unchanged(scenario.engine, before)


def test_isolation_failure_diagnostics_do_not_retain_foreign_ids(
    postgres_engine: Engine, tmp_path: Path
) -> None:
    """Run the real service test with its actual production SQL guard removed."""
    source = tmp_path / "test_isolation_control.py"
    source.write_text(
        "import inspect\n"
        "import os\n"
        "from pathlib import Path\n"
        "from test_category_service_postgres import category_service, service_setup\n"
        "from test_category_service_postgres import "
        "test_sql_order_and_mixed_unique_patch_rollback as exercise\n"
        "def test_sql_isolation_control(\n"
        "    category_service, service_setup, monkeypatch\n"
        "):\n"
        "    scenario, pair, _ = service_setup\n"
        "    insert = scenario.insert_category\n"
        "    def record_foreign(*args, **kwargs):\n"
        "        key = insert(*args, **kwargs)\n"
        "        if kwargs['ledger_id'] == pair.b.ledger_id:\n"
        "            Path(os.environ['GREENAPPLE_CONTROL_ID_FILE'])"
        ".write_text(str(key))\n"
        "        return key\n"
        "    monkeypatch.setattr(scenario, 'insert_category', record_foreign)\n"
        "    original = inspect.getsource(category_service.list_categories)\n"
        "    needle = 'select(*_PUBLIC_COLUMNS).where(\\n' "
        "+ '            Category.ledger_id == access.ledger_id\\n        )'\n"
        "    if original.count(needle) != 1:\n"
        "        raise AssertionError('Isolation control SQL target mismatch')\n"
        "    namespace = vars(category_service).copy()\n"
        "    exec(compile(original.replace(needle, 'select(*_PUBLIC_COLUMNS)'),\n"
        "        category_service.__file__, 'exec'), namespace)\n"
        "    monkeypatch.setattr(category_service, 'list_categories',\n"
        "        namespace['list_categories'])\n"
        "    exercise(category_service, service_setup)\n"
    )
    source.chmod(0o600)
    receipt, report = tmp_path / "foreign-id", tmp_path / "failure.xml"
    for artifact in (receipt, report):
        descriptor = os.open(artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
    database = "greenapple_020_isolation_control_" + uuid4().hex + "_test"
    control_url = postgres_engine.url.set(database=database)
    environment = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).parent.resolve()),
        "GREENAPPLE_TEST_DATABASE_URL": control_url.render_as_string(
            hide_password=False
        ),
        "GREENAPPLE_CONTROL_ID_FILE": str(receipt),
    }
    # The parent fixture already verified the local destructive-test target.
    # The child runs the unchanged empty-schema/migration guard on a newly created
    # random greenapple_*_test database; only this exact, successfully created DB
    # is dropped.
    with psycopg.connect(
        postgres_engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        ),
        autocommit=True,
    ) as admin:
        created = False
        try:
            admin.execute("SET statement_timeout = '5s'")
            admin.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
            )
            created = True
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "conftest",
                    str(source),
                    "-q",
                    "--tb=long",
                    "--junitxml=" + str(report),
                ],
                cwd=tmp_path,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            output = result.stdout + result.stderr + report.read_text()
            forbidden = UUID(receipt.read_text())
            intended_failure = result.returncode == 1 and (
                "Lists must contain exactly the authorized rows in SQL order" in output
                or "ID set or cardinality mismatch" in output
            )
            assert intended_failure, "Isolation control failed for an unintended reason"
            private_present = any(
                value in output.lower() for value in (str(forbidden), forbidden.hex)
            )
            assert not private_present, "Isolation diagnostics retained a foreign ID"
        finally:
            receipt.unlink(missing_ok=True)
            report.unlink(missing_ok=True)
            if created:
                admin.execute(
                    sql.SQL("DROP DATABASE {}").format(sql.Identifier(database))
                )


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
    contracts = import_module("app.categories.contracts")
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
        item = body.model_dump(mode="json")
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
            changed = (
                category_service.update_category(
                    access=access,
                    session=session,
                    category_id=key,
                    data=contracts.CategoryPatch(name="FOOD", is_active=False),
                )
            ).model_dump(mode="json")
            assert (
                changed["sort_order"] == 0
                and changed["created_at"] == item["created_at"]
            )
            assert changed["updated_at"] != item["updated_at"]
            before = observe(scenario.engine)
            category_service.deactivate_category(
                access=access, session=session, category_id=key
            )
            assert_category_state_unchanged(scenario.engine, before)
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
            assert_category_state_unchanged(scenario.engine, before)
            for status, expected_id in (("active", system), ("inactive", key)):
                listed = (
                    category_service.list_categories(
                        access=access, session=session, status=status
                    )
                ).model_dump(mode="json")["categories"]
                assert_ordered_category_ids(
                    (row["id"] for row in listed), expected=[expected_id]
                )
            assert (
                len(
                    (
                        category_service.list_categories(
                            access=access, session=session, status="all"
                        )
                    ).model_dump(mode="json")["categories"]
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

    contracts = import_module("app.categories.contracts")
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
                            Category.id == UUID(body.model_dump(mode="json")["id"])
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
    "phase", ["insert", "update", "model", "before_commit", "after_commit"]
)
def test_mutation_failures_do_not_escape(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    phase: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contracts = import_module("app.categories.contracts")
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
        if phase == "model":
            patch.setattr(contracts.CategoryResponse, "model_validate", serialization)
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
        if after != before:
            raise AssertionError("Failed operation changed category state") from None


def test_prepared_result_waits_for_actual_commit(
    category_service: ModuleType,
    service_setup: tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contracts = import_module("app.categories.contracts")
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    prepared, entered, release = threading.Event(), threading.Event(), threading.Event()
    real_json, real_commit = (
        contracts.CategoryResponse.model_validate,
        scenario.engine.dialect.do_commit,
    )

    def serialize(*args: Any, **kwargs: Any) -> CategoryResponse:
        result: CategoryResponse = real_json(*args, **kwargs)
        prepared.set()
        return result

    def commit(connection: Any) -> None:
        assert prepared.is_set()
        entered.set()
        assert release.wait(5)
        real_commit(connection)

    def operation() -> CategoryResponse:
        with Session(scenario.engine) as session:
            result: CategoryResponse = category_service.create_category(
                access=access,
                session=session,
                data=contracts.CategoryCreate(name="Gated", direction_scope="both"),
            )
            return result

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as workers:
        patch.setattr(contracts.CategoryResponse, "model_validate", serialize)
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
            delete(Category).where(
                Category.id == UUID(body.model_dump(mode="json")["id"])
            )
        )
