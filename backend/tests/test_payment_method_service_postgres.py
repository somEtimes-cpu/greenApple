import importlib
import importlib.util
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from payment_method_support import (
    ensure,
    methods,
    private_failures,
    snapshot,
    unchanged,
)
from sqlalchemy import Connection, event, select
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario
from test_category_service_postgres import service_setup as _setup

from app.auth.ledger import InsufficientLedgerRole, LedgerAccess
from app.models import PaymentMethod, User
from app.payment_methods.contracts import (
    CardCreate,
    CashCreate,
    PaymentMethodPatch,
    PaymentMethodResponse,
)

service_setup = _setup
Setup = tuple[TenantScenario, TenantPair, Callable[..., LedgerAccess]]


def require_service() -> ModuleType:
    assert importlib.util.find_spec("app.payment_methods.service") is not None, (
        "Payment services must exist"
    )
    return importlib.import_module("app.payment_methods.service")


@private_failures
def test_filters_order_roles_and_exact_scope(service_setup: Setup) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    with methods(scenario) as owned:
        access = resolve(pair.a.subject, pair.a.ledger_id)
        inactive = owned.commit_method(
            ledger_id=pair.a.ledger_id,
            type="card",
            last_four="0001",
            nickname="A",
            active=False,
        )
        cash = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="cash", nickname="Z"
        )
        card = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="card", last_four="0012", nickname="A"
        )
        owned.commit_method(
            ledger_id=pair.b.ledger_id, type="card", last_four="0012", nickname="A"
        )
        for status, expected in [
            ("active", [cash, card]),
            ("inactive", [inactive]),
            ("all", [cash, card, inactive]),
        ]:
            with Session(scenario.engine) as session:
                result = (
                    service.list_payment_methods(
                        access=access, session=session, status=status
                    )
                ).model_dump(mode="json")
            ensure([UUID(row["id"]) for row in result["payment_methods"]] == expected)
        assert pair.shared_ledger_id is not None
        viewer = resolve(pair.b.subject, pair.shared_ledger_id)
        with Session(scenario.engine) as session, pytest.raises(InsufficientLedgerRole):
            service.create_payment_method(
                access=viewer, session=session, data=CashCreate(type="cash")
            )
        with Session(scenario.engine) as session, pytest.raises(InsufficientLedgerRole):
            service.update_payment_method(
                access=viewer,
                session=session,
                payment_method_id=card,
                data=PaymentMethodPatch(active=False),
            )
        with Session(scenario.engine) as session, pytest.raises(InsufficientLedgerRole):
            service.deactivate_payment_method(
                access=viewer, session=session, payment_method_id=card
            )


@private_failures
def test_inactive_cash_conflicts_until_explicit_reactivation(
    service_setup: Setup,
) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="cash", active=False, nickname="Renamed"
        )
        before = snapshot(scenario.engine)
        with (
            Session(scenario.engine) as session,
            pytest.raises(service.PaymentMethodCashConflict),
        ):
            service.create_payment_method(
                access=access, session=session, data=CashCreate(type="cash")
            )
        unchanged(scenario.engine, before)
        with Session(scenario.engine) as session:
            result = (
                service.update_payment_method(
                    access=access,
                    session=session,
                    payment_method_id=key,
                    data=PaymentMethodPatch(active=True),
                )
            ).model_dump(mode="json")
        ensure(UUID(result["id"]) == key and result["active"])


@private_failures
def test_locked_merge_null_noops_and_foreign_targets(service_setup: Setup) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id,
            type="card",
            last_four="0012",
            nickname="1" * 6,
            network="2" * 5,
        )
        foreign = owned.commit_method(ledger_id=pair.b.ledger_id, type="cash")
        before = snapshot(scenario.engine)
        with (
            Session(scenario.engine) as session,
            pytest.raises(service.InvalidPaymentMethodRequest),
        ):
            service.update_payment_method(
                access=access,
                session=session,
                payment_method_id=key,
                data=PaymentMethodPatch(institution="3"),
            )
        unchanged(scenario.engine, before)
        for target in (foreign, uuid4()):
            with (
                Session(scenario.engine) as session,
                pytest.raises(service.PaymentMethodNotFound),
            ):
                service.update_payment_method(
                    access=access,
                    session=session,
                    payment_method_id=target,
                    data=PaymentMethodPatch(network=None),
                )
        with Session(scenario.engine) as session:
            changed = (
                service.update_payment_method(
                    access=access,
                    session=session,
                    payment_method_id=key,
                    data=PaymentMethodPatch(nickname=None, institution="Issuer"),
                )
            ).model_dump(mode="json")
        with Session(scenario.engine) as session:
            no_op = (
                service.update_payment_method(
                    access=access,
                    session=session,
                    payment_method_id=key,
                    data=PaymentMethodPatch(institution="Issuer"),
                )
            ).model_dump(mode="json")
        ensure(
            changed == no_op
            and changed["nickname"] is None
            and changed["network"] == "2" * 5
        )
        with Session(scenario.engine) as session:
            service.deactivate_payment_method(
                access=access, session=session, payment_method_id=key
            )
        before = snapshot(scenario.engine)
        with Session(scenario.engine) as session:
            service.deactivate_payment_method(
                access=access, session=session, payment_method_id=key
            )
        unchanged(scenario.engine, before)


def test_transactions_settings_and_pool_reset(service_setup: Setup) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    settings: list[tuple[object, ...]] = []

    def observe(connection: Connection, clause: object, *args: object) -> None:
        if getattr(clause, "is_select", False):
            settings.append(
                tuple(
                    connection.exec_driver_sql(
                        "SELECT current_setting('transaction_isolation'), "
                        "current_setting('transaction_read_only'), "
                        "current_setting('TimeZone'), current_setting('lock_timeout'), "
                        "current_setting('statement_timeout')"
                    ).one()
                )
            )

    event.listen(scenario.engine, "before_execute", observe)
    try:
        with Session(scenario.engine) as session:
            service.list_payment_methods(access=access, session=session, status="all")
    finally:
        event.remove(scenario.engine, "before_execute", observe)
    assert settings == [("read committed", "on", "UTC", "5s", "10s")]
    with scenario.engine.connect() as connection:
        assert connection.exec_driver_sql("SHOW lock_timeout").scalar_one() == "0"
        assert connection.exec_driver_sql("SHOW statement_timeout").scalar_one() == "0"


def test_rejects_caller_work_without_touching_it(service_setup: Setup) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with Session(scenario.engine) as session:
        pending = User(auth_subject="Not committed")
        session.add(pending)
        with pytest.raises(ValueError):
            service.list_payment_methods(access=access, session=session, status="all")
        assert pending in session.new and session.in_transaction() is not False
    with (
        scenario.engine.connect() as connection,
        connection.begin(),
        Session(connection) as session,
    ):
        with pytest.raises(ValueError):
            service.list_payment_methods(access=access, session=session, status="all")
        assert connection.in_transaction()


@pytest.mark.parametrize(
    "state,index,expected",
    [
        ("23505", "ux_payment_methods_ledger_cash", True),
        ("23505", "other", False),
        ("23503", "ux_payment_methods_ledger_cash", False),
        (None, "ux_payment_methods_ledger_cash", False),
    ],
)
def test_only_exact_cash_constraint_is_conflict(
    state: str | None, index: str, expected: bool
) -> None:
    service = require_service()
    original = Exception("private")
    original.sqlstate = state  # type: ignore[attr-defined]
    original.diag = SimpleNamespace(constraint_name=index)  # type: ignore[attr-defined]
    assert service._cash_conflict(DBAPIError(None, None, original)) is expected


@pytest.mark.parametrize(
    "phase", ["insert", "update", "model", "before_commit", "after_commit"]
)
@private_failures
def test_failures_rollback_or_preserve_uncertain_committed_write(
    service_setup: Setup, phase: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with methods(scenario) as owned:
        key = owned.commit_method(
            ledger_id=pair.a.ledger_id, type="card", last_four="0012", nickname="Before"
        )
        before = snapshot(scenario.engine)
        real_execute = Connection.execute
        real_commit = scenario.engine.dialect.do_commit

        def execute(
            connection: Connection, statement: Any, *args: Any, **kwargs: Any
        ) -> Any:
            result = real_execute(connection, statement, *args, **kwargs)
            if getattr(
                getattr(statement, "table", None), "name", None
            ) == "payment_methods" and (
                (phase == "insert" and getattr(statement, "is_insert", False))
                or (phase == "update" and getattr(statement, "is_update", False))
            ):
                raise RuntimeError("private failure")
            return result

        def commit(connection: Any) -> None:
            if phase == "after_commit":
                real_commit(connection)
                raise DBAPIError(
                    None,
                    None,
                    psycopg.OperationalError("private failure"),
                    connection_invalidated=True,
                )
            raise RuntimeError("private failure")

        def serialize(*args: Any, **kwargs: Any) -> str:
            raise RuntimeError("private failure")

        with monkeypatch.context() as patch, Session(scenario.engine) as session:
            patch.setattr(Connection, "execute", execute)
            if phase in {"before_commit", "after_commit"}:
                patch.setattr(scenario.engine.dialect, "do_commit", commit)
            if phase == "model":
                patch.setattr(PaymentMethodResponse, "model_validate", serialize)
            with pytest.raises(
                service.PaymentMethodUnavailable
                if phase == "after_commit"
                else RuntimeError
            ):
                if phase == "insert":
                    service.create_payment_method(
                        access=access,
                        session=session,
                        data=CardCreate(type="card", last_four="0012"),
                    )
                else:
                    service.update_payment_method(
                        access=access,
                        session=session,
                        payment_method_id=key,
                        data=PaymentMethodPatch(nickname="After"),
                    )
        if phase == "after_commit":
            with scenario.engine.connect() as connection:
                ensure(
                    connection.scalar(
                        select(PaymentMethod.nickname).where(PaymentMethod.id == key)
                    )
                    == "After"
                )
        else:
            unchanged(scenario.engine, before)


@private_failures
def test_service_does_not_return_before_commit(
    service_setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)
    with methods(scenario) as owned:
        key = owned.commit_method(ledger_id=pair.a.ledger_id, type="cash")
        entered, release = threading.Event(), threading.Event()
        real_commit = scenario.engine.dialect.do_commit

        def commit(connection: Any) -> None:
            entered.set()
            ensure(release.wait(5))
            real_commit(connection)

        def operation() -> PaymentMethodResponse:
            with Session(scenario.engine) as session:
                result: PaymentMethodResponse = service.update_payment_method(
                    access=access,
                    session=session,
                    payment_method_id=key,
                    data=PaymentMethodPatch(nickname="After"),
                )
                return result

        with (
            monkeypatch.context() as patch,
            ThreadPoolExecutor(max_workers=1) as workers,
        ):
            patch.setattr(scenario.engine.dialect, "do_commit", commit)
            future = workers.submit(operation)
            try:
                ensure(entered.wait(5) and not future.done())
            finally:
                release.set()
            ensure(bool(future.result(timeout=5)))


@pytest.mark.parametrize("kind", ["pool", "connection", "programming"])
def test_narrow_acquisition_failure_classification(
    service_setup: Setup, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = require_service()
    scenario, pair, resolve = service_setup
    access = resolve(pair.a.subject, pair.a.ledger_id)

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        if kind == "pool":
            raise TimeoutError("private")
        raise DBAPIError(
            None,
            None,
            psycopg.OperationalError("private")
            if kind == "connection"
            else psycopg.ProgrammingError("private"),
        )

    with Session(scenario.engine) as session:
        monkeypatch.setattr(session, "connection", unavailable)
        with pytest.raises(
            DBAPIError if kind == "programming" else service.PaymentMethodUnavailable
        ):
            service.list_payment_methods(access=access, session=session, status="all")
