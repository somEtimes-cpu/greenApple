"""PEI-024-local exact ownership and complete private aggregate snapshots.

PYTEST_DONT_REWRITE
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from _pytest.logging import LogCaptureHandler
from _pytest.outcomes import Failed
from fastapi.testclient import TestClient
from payment_method_support import Methods
from sqlalchemy import Engine, delete, insert, or_, select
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
