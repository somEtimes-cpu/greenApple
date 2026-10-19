"""Exact acknowledged target ownership; private values never enter diagnostics.

PYTEST_DONT_REWRITE
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module
from threading import Lock
from typing import Any, Literal, cast
from uuid import UUID

import pytest
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed
from fastapi import FastAPI
from sqlalchemy import Engine, delete, event, or_, select
from transaction_api_support import AggregateSetup

from app.auth.ledger import LedgerAccess
from app.models import AuditEvent

TargetEvent = Literal[
    "monthly_target.created", "monthly_target.updated", "monthly_target.cleared"
]


@dataclass(frozen=True, repr=False)
class TargetSnapshot:
    rows: tuple[tuple[object, ...], ...]

    def __repr__(self) -> str:
        return "<private complete monthly target snapshot>"


def snapshot_targets(engine: Engine) -> TargetSnapshot:
    target = import_module("app.models.monthly_target").MonthlyTarget
    with engine.connect() as observer, observer.begin():
        observer.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        return TargetSnapshot(
            tuple(
                tuple(row)
                for row in observer.execute(select(target).order_by(target.id))
            )
        )


def target_path(ledger_id: UUID | str, target_id: UUID | str | None = None) -> str:
    path = f"/api/v1/ledgers/{ledger_id}/monthly-targets"
    return path if target_id is None else f"{path}/{target_id}"


@dataclass(repr=False)
class TargetMutationWitness:
    _access: LedgerAccess
    _target: UUID | None
    _event_type: TargetEvent
    _engine_id: int
    _inserted: set[UUID] = field(default_factory=set)
    _audits: set[UUID] = field(default_factory=set)
    _generated: set[UUID] = field(default_factory=set)
    _identity: tuple[int, int, int] | None = None
    _commits: int = 0
    _deleted: bool = False
    _invalid: bool = False
    _outcome: str = "unstarted"

    def __repr__(self) -> str:
        return "<private operation-correlated monthly target witness>"


@dataclass(repr=False)
class TargetSetup:
    base: AggregateSetup
    targets: set[UUID] = field(default_factory=set)
    audits: set[UUID] = field(default_factory=set)

    def __repr__(self) -> str:
        return "<private monthly target setup>"

    def reconcile(self, witness: TargetMutationWitness) -> None:
        client_engine = cast(FastAPI, self.base.client.app).state.provisioning_engine
        if witness._invalid or (
            witness._engine_id != id(self.base.engine)
            and (
                witness._engine_id != id(client_engine)
                or client_engine.url != self.base.engine.url
            )
        ):
            raise ValueError("Unverified monthly target operation.")
        if witness._outcome == "unstarted":
            raise ValueError("Unverified monthly target operation.")
        if witness._outcome == "rolled_back":
            return
        if witness._outcome != "committed" or witness._commits != 1:
            raise ValueError("Unverified monthly target operation.")
        pair = self.base.pair
        ledgers = {pair.a.ledger_id, pair.b.ledger_id, pair.shared_ledger_id}
        if witness._access.ledger_id not in ledgers or witness._access.user_id not in {
            pair.a.user_id,
            pair.b.user_id,
        }:
            raise ValueError("Unverified monthly target operation.")
        key = witness._target
        if not witness._inserted and not witness._audits and not witness._deleted:
            return
        if (
            key is None
            or len(witness._audits) != 1
            or witness._audits & self.audits
            or (witness._inserted and witness._inserted != {key})
            or (witness._inserted and key in self.targets)
            or (not witness._inserted and key not in self.targets)
            or (witness._deleted != (witness._event_type == "monthly_target.cleared"))
            or (
                bool(witness._inserted)
                != (witness._event_type == "monthly_target.created")
            )
        ):
            raise ValueError("Unverified monthly target operation.")
        verified = False
        try:
            target = import_module("app.models.monthly_target").MonthlyTarget
            with self.base.engine.connect() as observer, observer.begin():
                observer.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
                ledger = observer.scalar(
                    select(target.ledger_id).where(target.id == key)
                )
                row_matches = not (
                    (witness._inserted and ledger != witness._access.ledger_id)
                    or (ledger is not None and ledger != witness._access.ledger_id)
                    or (witness._deleted and ledger is not None)
                )
                observed = set(
                    observer.scalars(
                        select(AuditEvent.id).where(
                            AuditEvent.id.in_(witness._audits),
                            AuditEvent.ledger_id == witness._access.ledger_id,
                            AuditEvent.user_id == witness._access.user_id,
                            AuditEvent.resource_id == key,
                            AuditEvent.resource_type == "monthly_target",
                            AuditEvent.event_type == witness._event_type,
                            AuditEvent.request_id.is_not(None),
                            AuditEvent.metadata_json.is_(None),
                        )
                    )
                )
                verified = row_matches and observed == witness._audits
        except Exception:
            verified = False
        if not verified:
            raise ValueError("Unverified monthly target operation.") from None
        self.targets.update(witness._inserted)
        self.audits.update(witness._audits)

    def cleanup(self) -> None:
        client_engine = cast(FastAPI, self.base.client.app).state.provisioning_engine
        with _lock:
            if any(
                engine is self.base.engine or engine is client_engine
                for engine in _drivers
            ):
                raise ValueError(
                    "Monthly target cleanup requires finished observations"
                )
        target = import_module("app.models.monthly_target").MonthlyTarget
        pair = self.base.pair
        ledgers = {pair.a.ledger_id, pair.b.ledger_id}
        if pair.shared_ledger_id is not None:
            ledgers.add(pair.shared_ledger_id)
        with self.base.engine.begin() as connection:
            unknown_target = connection.scalar(
                select(target.id)
                .where(target.ledger_id.in_(ledgers), target.id.not_in(self.targets))
                .limit(1)
            )
            unknown_audit = connection.scalar(
                select(AuditEvent.id)
                .where(
                    AuditEvent.resource_type == "monthly_target",
                    or_(
                        AuditEvent.resource_id.in_(self.targets),
                        AuditEvent.ledger_id.in_(ledgers),
                        AuditEvent.user_id.in_({pair.a.user_id, pair.b.user_id}),
                    ),
                    AuditEvent.id.not_in(self.audits),
                )
                .limit(1)
            )
            if unknown_target is not None or unknown_audit is not None:
                raise ValueError("Monthly target cleanup refuses unowned references")
            connection.execute(delete(AuditEvent).where(AuditEvent.id.in_(self.audits)))
            connection.execute(delete(target).where(target.id.in_(self.targets)))
        self.targets.clear()
        self.audits.clear()


_operation: ContextVar[TargetMutationWitness | None] = ContextVar(
    "monthly_target_test_operation", default=None
)
_lock = Lock()
_allocator_users = 0
_original_uuid: Callable[[], UUID] | None = None


def _observe_uuid(original: Callable[[], UUID]) -> Callable[[], UUID]:
    def generated() -> UUID:
        key = original()
        witness = _operation.get()
        if witness is not None:
            witness._generated.add(key)
        return key

    return generated


@dataclass(repr=False)
class _TargetDriverObservation:
    commit: Callable[[Any], None]
    rollback: Callable[[Any], None]
    listeners: tuple[tuple[str, Callable[..., None]], ...]
    users: int = 0


_drivers: dict[Engine, _TargetDriverObservation] = {}


@contextmanager
def observe_mutation(
    engine: Engine,
    *,
    access: LedgerAccess,
    target_id: UUID | None = None,
    event_type: TargetEvent,
) -> Iterator[TargetMutationWitness]:
    service = import_module("app.monthly_targets.service")
    global _allocator_users, _original_uuid
    if _operation.get() is not None:
        raise ValueError("Monthly target observation cannot nest")
    witness = TargetMutationWitness(access, target_id, event_type, id(engine))

    def before(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        current = _operation.get()
        if current is None or id(connection.engine) != current._engine_id:
            return
        compiled = getattr(context, "compiled", None)
        if compiled is None:
            return
        table = getattr(getattr(compiled.statement, "table", None), "name", None)
        if table not in {
            "monthly_targets",
            "audit_events",
        } and "monthly_targets" not in str(compiled.statement):
            return
        # Real HTTP authorization has its own earlier root; only resource SQL
        # binds this witness, never membership lookup or transaction settings.
        identity = (
            id(connection),
            id(connection.get_transaction()),
            id(connection.connection.driver_connection),
        )
        if current._identity is None:
            current._identity = identity
            current._outcome = "active"
        elif current._identity != identity:
            current._invalid = True

    def after(
        connection: Any,
        cursor: Any,
        statement: Any,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        current = _operation.get()
        if current is None or id(connection.engine) != current._engine_id:
            return
        table = getattr(
            getattr(getattr(context.compiled, "statement", None), "table", None),
            "name",
            None,
        )
        if table not in {"monthly_targets", "audit_events"}:
            return
        if not (context.isinsert or context.isdelete):
            return
        if executemany or not isinstance(parameters, dict):
            current._invalid = True
            return
        if context.isdelete:
            if (
                table != "monthly_targets"
                or current._target is None
                or current._target not in parameters.values()
                or current._access.ledger_id not in parameters.values()
                or cursor.rowcount != 1
            ):
                current._invalid = True
            else:
                current._deleted = True
            return
        key = parameters.get("id")
        if (
            not isinstance(key, UUID)
            or key not in current._generated
            or parameters.get("ledger_id") != current._access.ledger_id
        ):
            current._invalid = True
            return
        current._generated.discard(key)
        if table == "monthly_targets":
            if current._target is not None or current._inserted:
                current._invalid = True
            current._target = key
            current._inserted.add(key)
        else:
            if (
                parameters.get("resource_id") != current._target
                or parameters.get("user_id") != current._access.user_id
                or parameters.get("resource_type") != "monthly_target"
                or parameters.get("event_type") != current._event_type
            ):
                current._invalid = True
            current._audits.add(key)

    def committing(connection: Any) -> None:
        current = _operation.get()
        if current is not None and current._identity is not None:
            identity = (id(connection), id(connection.get_transaction()))
            if identity == current._identity[:2]:
                current._commits += 1

    with _lock:
        if _allocator_users == 0:
            original = cast(Callable[[], UUID], getattr(service, "uuid4"))
            _original_uuid = original
            setattr(service, "uuid4", _observe_uuid(original))
        _allocator_users += 1
        if engine not in _drivers:
            state = _TargetDriverObservation(
                engine.dialect.do_commit,
                engine.dialect.do_rollback,
                (
                    ("before_cursor_execute", before),
                    ("after_cursor_execute", after),
                    ("commit", committing),
                ),
            )
            _drivers[engine] = state

            def matches(driver: Any, current: TargetMutationWitness | None) -> bool:
                return (
                    current is not None
                    and current._identity is not None
                    and id(getattr(driver, "driver_connection", driver))
                    == current._identity[2]
                )

            def commit(driver: Any) -> None:
                current = _operation.get()
                try:
                    state.commit(driver)
                except BaseException:
                    if matches(driver, current) and current is not None:
                        current._outcome = "uncertain"
                    raise
                if matches(driver, current) and current is not None:
                    current._outcome = "committed"
                    if current._commits != 1:
                        current._invalid = True

            def rollback(driver: Any) -> None:
                current = _operation.get()
                state.rollback(driver)
                if (
                    matches(driver, current)
                    and current is not None
                    and current._commits == 0
                ):
                    current._outcome = "rolled_back"

            setattr(engine.dialect, "do_commit", commit)
            setattr(engine.dialect, "do_rollback", rollback)
            for name, callback in state.listeners:
                event.listen(engine, name, callback)
        _drivers[engine].users += 1
    token = _operation.set(witness)
    try:
        yield witness
    finally:
        witness._generated.clear()
        _operation.reset(token)
        with _lock:
            state = _drivers[engine]
            state.users -= 1
            if state.users == 0:
                for name, callback in state.listeners:
                    event.remove(engine, name, callback)
                setattr(engine.dialect, "do_commit", state.commit)
                setattr(engine.dialect, "do_rollback", state.rollback)
                del _drivers[engine]
            _allocator_users -= 1
            if _allocator_users == 0:
                setattr(service, "uuid4", _original_uuid)
                _original_uuid = None


@pytest.fixture
def monthly_target_setup(request: pytest.FixtureRequest) -> Iterator[TargetSetup]:
    # The existing aggregate fixture owns setup/teardown and its own private boundary.
    base = request.getfixturevalue("transaction_api_setup")
    setup = TargetSetup(base)
    try:
        yield setup
    finally:
        failed = False
        try:
            setup.cleanup()
        except (Exception, Failed):
            failed = True
        if failed:
            for handler in logging.getLogger().handlers:
                if isinstance(handler, LogCaptureHandler):
                    handler.clear()
            raise AssertionError(
                "Private monthly target fixture cleanup failed"
            ) from None
