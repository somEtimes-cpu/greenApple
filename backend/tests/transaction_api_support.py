"""PEI-024-local exact ownership and complete private aggregate snapshots.

PYTEST_DONT_REWRITE
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from threading import Lock
from typing import Any
from uuid import UUID, uuid4

import pytest
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed
from fastapi.testclient import TestClient
from payment_method_support import Methods
from sqlalchemy import Engine, delete, event, insert, or_, select
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario, verify_token

from app.auth.ledger import LedgerAccess, require_ledger_access
from app.models import (
    AuditEvent,
    Category,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    TransactionDirection,
    TransactionKind,
    User,
)


@dataclass(frozen=True, repr=False)
class AggregateSnapshot:
    rows: tuple[Any, ...]

    def __repr__(self) -> str:
        return "<private complete eight-table aggregate snapshot>"


def snapshot_aggregate_database(engine: Engine) -> AggregateSnapshot:
    with engine.connect() as connection, connection.begin():
        connection.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        return AggregateSnapshot(
            tuple(
                tuple(
                    connection.execute(
                        select(model).order_by(*model.__table__.primary_key)
                    )
                )
                for model in (
                    User,
                    Ledger,
                    LedgerMembership,
                    Category,
                    PaymentMethod,
                    Transaction,
                    TransactionAllocation,
                    AuditEvent,
                )
            )
        )


@dataclass(repr=False)
class AggregateOwnership:
    scenario: TenantScenario
    parents: set[UUID] = field(default_factory=set)
    allocations: set[UUID] = field(default_factory=set)
    audits: set[UUID] = field(default_factory=set)

    def __repr__(self) -> str:
        return "<exact acknowledged aggregate ownership>"

    def reconcile(self, witness: "CreationWitness") -> None:
        if witness.invalid:
            raise ValueError("Aggregate operation witness is invalid")
        if witness.outcome == "rolled_back":
            return
        if not (witness.parents or witness.allocations or witness.audits):
            return
        if witness.outcome != "committed":
            raise ValueError("Aggregate commit acknowledgement unavailable")
        target = witness.target
        if (
            target is None
            or witness.ledger_id not in self.scenario._ledgers
            or witness.user_id not in self.scenario._users
        ):
            raise ValueError("Aggregate witness requires owned operation scope")
        if witness.parents:
            if (
                witness.parents != {target}
                or len(witness.audits) != 1
                or target in self.parents
            ):
                raise ValueError("Aggregate creation evidence is incomplete")
        elif target not in self.parents:
            raise ValueError("Aggregate mutation requires an owned parent")
        with self.scenario.engine.connect() as observer, observer.begin():
            observer.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            row = observer.execute(
                select(Transaction.ledger_id, Transaction.created_by_user_id).where(
                    Transaction.id == target
                )
            ).one_or_none()
            if (
                row is None
                or row.ledger_id != witness.ledger_id
                or (witness.parents and row.created_by_user_id != witness.user_id)
            ):
                raise ValueError("Committed aggregate creation evidence mismatch")
            children = set(
                observer.scalars(
                    select(TransactionAllocation.id).where(
                        TransactionAllocation.ledger_id == witness.ledger_id,
                        TransactionAllocation.transaction_id == target,
                    )
                )
            )
            events = list(
                observer.execute(
                    select(AuditEvent).where(AuditEvent.resource_id == target)
                ).mappings()
            )
            if not witness.allocations.issubset(children) or not children.issubset(
                self.allocations | witness.allocations
            ):
                raise ValueError("Committed aggregate child evidence mismatch")
            if {row["id"] for row in events} - (self.audits | witness.audits):
                raise ValueError("Aggregate reconciliation refuses unowned events")
            found = {
                row["id"]
                for row in events
                if row["id"] in witness.audits
                and row["ledger_id"] == witness.ledger_id
                and row["user_id"] == witness.user_id
                and row["resource_type"] == "transaction"
                and row["event_type"] == witness.event_type
            }
            if found != witness.audits:
                raise ValueError("Committed aggregate audit evidence mismatch")
        self.parents.update(witness.parents)
        self.allocations.update(witness.allocations)
        self.audits.update(witness.audits)

    def cleanup(self) -> None:
        self.scenario._require_setup_finished()
        with self.scenario.engine.begin() as connection:
            # Refuse unknown references before deleting any owned key. Audit
            # resource_id deliberately has no FK: inspect it explicitly.
            unknown_audit = connection.scalar(
                select(AuditEvent.id)
                .where(
                    or_(
                        AuditEvent.resource_id.in_(self.parents),
                        AuditEvent.ledger_id.in_(self.scenario._ledgers),
                        AuditEvent.user_id.in_(self.scenario._users),
                    ),
                    AuditEvent.id.not_in(self.audits),
                )
                .limit(1)
            )
            unknown_child = connection.scalar(
                select(TransactionAllocation.id)
                .where(
                    or_(
                        TransactionAllocation.transaction_id.in_(self.parents),
                        TransactionAllocation.ledger_id.in_(self.scenario._ledgers),
                        TransactionAllocation.category_id.in_(
                            self.scenario._categories
                        ),
                    ),
                    TransactionAllocation.id.not_in(self.allocations),
                )
                .limit(1)
            )
            unknown_parent = connection.scalar(
                select(Transaction.id)
                .where(
                    or_(
                        Transaction.ledger_id.in_(self.scenario._ledgers),
                        Transaction.created_by_user_id.in_(self.scenario._users),
                    ),
                    Transaction.id.not_in(self.parents),
                )
                .limit(1)
            )
            if any(
                key is not None
                for key in (unknown_audit, unknown_child, unknown_parent)
            ):
                raise ValueError("Aggregate cleanup refuses unowned references")
            connection.execute(delete(AuditEvent).where(AuditEvent.id.in_(self.audits)))
            connection.execute(
                delete(TransactionAllocation).where(
                    TransactionAllocation.id.in_(self.allocations)
                )
            )
            connection.execute(
                delete(Transaction).where(Transaction.id.in_(self.parents))
            )
        self.audits.clear()
        self.allocations.clear()
        self.parents.clear()


@dataclass(repr=False)
class AggregateSetup:
    scenario: TenantScenario
    pair: TenantPair
    client: TestClient
    token_for: Callable[..., str]
    ownership: AggregateOwnership
    payments: Methods
    categories: dict[str, tuple[UUID, ...]]
    _stack: ExitStack

    def __repr__(self) -> str:
        return "<private transaction API setup>"

    @property
    def engine(self) -> Engine:
        return self.scenario.engine

    def access(
        self, actor: str = "a", *, ledger_id: UUID | None = None
    ) -> LedgerAccess:
        tenant = self.pair.a if actor == "a" else self.pair.b
        identity = verify_token(
            self.client, token=self.token_for(subject=tenant.subject)
        )
        with Session(self.engine) as session:
            return require_ledger_access(
                identity=identity,
                ledger_id=ledger_id or tenant.ledger_id,
                minimum_role="viewer",
                session=session,
                trusted_issuer=identity.issuer,
            )

    def commit_parent(self, actor: str = "a", **overrides: Any) -> UUID:
        tenant = self.pair.a if actor == "a" else self.pair.b
        values = {
            "ledger_id": tenant.ledger_id,
            "created_by_user_id": tenant.user_id,
            "direction": TransactionDirection.OUTFLOW,
            "transaction_kind": TransactionKind.PURCHASE,
            "amount": Decimal("12.0000"),
            "currency": "USD",
            "occurred_on": date(2026, 1, 2),
            "merchant_display_name": "Private aggregate merchant",
            "notes": "Private aggregate notes",
            **overrides,
        }
        if (
            values["ledger_id"] not in self.scenario._ledgers
            or values["created_by_user_id"] not in self.scenario._users
        ):
            raise ValueError("Aggregate setup requires owned ledger and creator")
        key = uuid4()
        with self.engine.begin() as connection:
            connection.execute(insert(Transaction).values(id=key, **values))
        self.ownership.parents.add(key)
        return key


def _prepare(request: pytest.FixtureRequest) -> AggregateSetup:
    stack = ExitStack()
    try:
        scenario = stack.enter_context(request.getfixturevalue("tenant_scenario")())
        client = stack.enter_context(request.getfixturevalue("tenant_client")())
        pair = scenario.commit_pair(shared_roles=("editor", "viewer"))
        payments = Methods(scenario)
        owner = AggregateOwnership(scenario)
        stack.callback(payments.cleanup)
        stack.callback(owner.cleanup)
        categories: dict[str, tuple[UUID, ...]] = {}
        ledgers = {"a": pair.a.ledger_id, "b": pair.b.ledger_id}
        if pair.shared_ledger_id is not None:
            ledgers["shared"] = pair.shared_ledger_id
        for actor, ledger in ledgers.items():
            with scenario.engine.begin() as connection:
                categories[actor] = (
                    scenario.insert_category(
                        connection,
                        ledger_id=ledger,
                        name="Private shared category",
                        direction_scope="both",
                    ),
                    scenario.insert_category(
                        connection,
                        ledger_id=ledger,
                        name="Private outflow category",
                        direction_scope="outflow",
                    ),
                    scenario.insert_category(
                        connection,
                        ledger_id=ledger,
                        name="Private inflow category",
                        direction_scope="inflow",
                    ),
                    scenario.insert_category(
                        connection,
                        ledger_id=ledger,
                        name="Unclassified",
                        direction_scope="both",
                        is_system=True,
                    ),
                )
        return AggregateSetup(
            scenario,
            pair,
            client,
            request.getfixturevalue("token_for"),
            owner,
            payments,
            categories,
            stack,
        )
    except BaseException:
        stack.close()
        raise


def _clear_private_logs() -> None:
    for handler in logging.getLogger().handlers:
        if isinstance(handler, LogCaptureHandler):
            handler.clear()


@dataclass(repr=False)
class CreationWitness:
    # Exact entity keys, necessary expected scope, fixed counters/outcomes only.
    # No SQL, parameters, ORM/Connection/driver objects, financial values or receipt.
    parents: set[UUID] = field(default_factory=set)
    allocations: set[UUID] = field(default_factory=set)
    audits: set[UUID] = field(default_factory=set)
    ledger_id: UUID | None = None
    user_id: UUID | None = None
    target: UUID | None = None
    event_type: str | None = None
    outcome: str = "unstarted"
    invalid: bool = False
    commits: int = 0
    _connection_id: int | None = None
    _root_id: int | None = None
    _driver_id: int | None = None
    _rollback_pending: bool = False
    _generated: set[UUID] = field(default_factory=set)

    def __repr__(self) -> str:
        return "<redacted operation-correlated aggregate commit witness>"

    def expect_identity(
        self,
        *,
        ledger_id: UUID,
        user_id: UUID,
        transaction_id: UUID | None = None,
        event_type: str | None = None,
    ) -> None:
        self.ledger_id, self.user_id = ledger_id, user_id
        self.target, self.event_type = transaction_id, event_type


_operation: ContextVar[CreationWitness | None] = ContextVar(
    "transaction_api_test_operation", default=None
)
_spy_lock = Lock()
_allocator_users = 0
_original_allocators: dict[str, Callable[[], UUID]] = {}


def _allocate(name: str) -> UUID:
    key = _original_allocators[name]()
    witness = _operation.get()
    if witness is not None:
        witness._generated.add(key)
    return key


def _parent_or_audit_key() -> UUID:
    return _allocate("transaction")


def _child_key() -> UUID:
    return _allocate("allocation")


@dataclass(repr=False)
class _DriverSpy:
    commit: Callable[[Any], None]
    rollback: Callable[[Any], None]
    users: int = 0


_driver_spies: dict[Engine, _DriverSpy] = {}


@contextmanager
def observe_mutation(engine: Engine) -> Iterator[CreationWitness]:
    from app import allocation_service, transaction_service

    global _allocator_users
    witness = CreationWitness()
    token = _operation.set(witness)

    def executed(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if _operation.get() is not witness or executemany or not context.isinsert:
            return
        compiled = context.compiled
        table = getattr(
            getattr(getattr(compiled, "statement", None), "table", None), "name", None
        )
        if table not in {"transactions", "transaction_allocations", "audit_events"}:
            return
        # Inspect only during this callback. No SQL/parameter representation,
        # execution context or RETURNING rows are retained or consumed.
        if (
            not isinstance(parameters, dict)
            or parameters.get("id") not in witness._generated
        ):
            witness.invalid = True
            return
        driver_id = id(connection.connection.driver_connection)
        connection_id, root_id = id(connection), id(connection.get_transaction())
        if witness._connection_id is None:
            witness._connection_id, witness._root_id, witness._driver_id = (
                connection_id,
                root_id,
                driver_id,
            )
        if (connection_id, root_id, driver_id) != (
            witness._connection_id,
            witness._root_id,
            witness._driver_id,
        ) or parameters.get("ledger_id") != witness.ledger_id:
            witness.invalid = True
        key = parameters["id"]
        witness._generated.discard(key)
        if table == "transactions":
            if (
                witness.target is not None
                or parameters.get("created_by_user_id") != witness.user_id
            ):
                witness.invalid = True
            witness.target = key
            witness.parents.add(key)
        elif table == "transaction_allocations":
            if parameters.get("transaction_id") != witness.target:
                witness.invalid = True
            witness.allocations.add(key)
        else:
            if (
                parameters.get("resource_id") != witness.target
                or parameters.get("resource_type") != "transaction"
                or parameters.get("user_id") != witness.user_id
                or parameters.get("event_type") != witness.event_type
            ):
                witness.invalid = True
            witness.audits.add(key)
        witness.outcome = "active"

    def committing(connection: Any) -> None:
        if (
            _operation.get() is witness
            and id(connection) == witness._connection_id
            and id(connection.get_transaction()) == witness._root_id
        ):
            witness.commits += 1

    def rolling_back(connection: Any) -> None:
        if (
            _operation.get() is witness
            and id(connection) == witness._connection_id
            and id(connection.get_transaction()) == witness._root_id
        ):
            witness._rollback_pending = True

    with _spy_lock:
        if _allocator_users == 0:
            _original_allocators["transaction"] = transaction_service.uuid4
            _original_allocators["allocation"] = allocation_service.uuid4
            transaction_service.uuid4 = _parent_or_audit_key
            allocation_service.uuid4 = _child_key
        _allocator_users += 1
        if engine not in _driver_spies:
            state = _DriverSpy(engine.dialect.do_commit, engine.dialect.do_rollback)
            _driver_spies[engine] = state

            def commit(driver: Any) -> None:
                current = _operation.get()
                matches = (
                    current is not None
                    and id(getattr(driver, "driver_connection", driver))
                    == current._driver_id
                )
                try:
                    state.commit(driver)
                except BaseException:
                    if matches and current is not None:
                        current.outcome = "uncertain"
                    raise
                if matches and current is not None:
                    if current.commits == 1:
                        current.outcome = "committed"
                    else:
                        current.invalid = True

            def rollback(driver: Any) -> None:
                current = _operation.get()
                state.rollback(driver)
                if (
                    current is not None
                    and id(getattr(driver, "driver_connection", driver))
                    == current._driver_id
                    and current._rollback_pending
                    and current.commits == 0
                ):
                    current.outcome = "rolled_back"

            setattr(engine.dialect, "do_commit", commit)
            setattr(engine.dialect, "do_rollback", rollback)
        _driver_spies[engine].users += 1
    listeners = (
        ("after_cursor_execute", executed),
        ("commit", committing),
        ("rollback", rolling_back),
    )
    for name, callback in listeners:
        event.listen(engine, name, callback)
    try:
        yield witness
    finally:
        for name, callback in listeners:
            event.remove(engine, name, callback)
        witness._generated.clear()
        _operation.reset(token)
        with _spy_lock:
            state = _driver_spies[engine]
            state.users -= 1
            if state.users == 0:
                setattr(engine.dialect, "do_commit", state.commit)
                setattr(engine.dialect, "do_rollback", state.rollback)
                del _driver_spies[engine]
            _allocator_users -= 1
            if _allocator_users == 0:
                transaction_service.uuid4 = _original_allocators.pop("transaction")
                allocation_service.uuid4 = _original_allocators.pop("allocation")


@pytest.fixture
def transaction_api_setup(request: pytest.FixtureRequest) -> Iterator[AggregateSetup]:
    # Request is the only fixture argument. Complete sensitive setup/cleanup
    # frames and exception chains unwind BEFORE a new fixed failure is raised.
    failed = False
    setup = None
    try:
        setup = _prepare(request)
    except (Exception, Failed):
        failed = True
    if failed:
        _clear_private_logs()
        raise AssertionError("Private aggregate fixture setup failed") from None
    assert setup is not None
    try:
        yield setup
    finally:
        failed = False
        try:
            setup._stack.close()
        except (Exception, Failed):
            failed = True
        if failed:
            _clear_private_logs()
            raise AssertionError("Private aggregate fixture cleanup failed") from None
