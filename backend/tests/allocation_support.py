"""Allocation-local exact snapshots/commit ownership. No product responsibilities.

PYTEST_DONT_REWRITE
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session
from tenant_support import TenantPair, TenantScenario, verify_token
from test_category_http import HTTPSetup
from test_category_http import category_http_setup as _category_http_setup
from transaction_support import Transactions, table_snapshot_rows, transactions

from app.auth.ledger import LedgerAccess, require_ledger_access
from app.models import (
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
from app.transactions.allocations_contracts import AllocationInput, AllocationSetResult

category_http_setup = _category_http_setup


@dataclass(frozen=True, repr=False)
class AllocationSnapshot:
    rows: tuple[Any, ...]

    def __repr__(self) -> str:
        return "<private complete allocation database snapshot>"


def snapshot_allocation_database(engine: Engine) -> AllocationSnapshot:
    with engine.connect() as connection, connection.begin():
        connection.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        return AllocationSnapshot(
            tuple(
                tuple(table_snapshot_rows(connection, model.__tablename__))
                if model in (User, Transaction)
                else tuple(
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
                )
            )
        )


@dataclass(repr=False)
class AllocationOwnership:
    engine: Engine
    _ids: set[UUID] = field(default_factory=set)

    def __repr__(self) -> str:
        return "<exact committed allocation ownership>"

    def record_committed_creations(self, *, ids: tuple[UUID, ...]) -> None:
        # Caller knows these are generated creations (not retained result rows)
        # and must call only after acknowledged outer commit.
        self._ids.update(ids)

    def cleanup(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                delete(TransactionAllocation).where(
                    TransactionAllocation.id.in_(self._ids)
                )
            )
        self._ids.clear()


@contextmanager
def allocations_owned(scenario: TenantScenario) -> Iterator[AllocationOwnership]:
    owner = AllocationOwnership(scenario.engine)
    try:
        yield owner
    finally:
        owner.cleanup()


@dataclass(repr=False)
class AllocationSetup:
    scenario: TenantScenario
    pair: TenantPair
    client: TestClient
    token_for: Callable[..., str]
    facts: Transactions
    ownership: AllocationOwnership
    parents: dict[str, UUID]
    categories: dict[str, tuple[UUID, ...]]

    def __repr__(self) -> str:
        return "<private allocation setup>"

    def access(
        self, actor: str = "a", *, ledger_id: UUID | None = None
    ) -> LedgerAccess:
        tenant = self.pair.a if actor == "a" else self.pair.b
        identity = verify_token(
            self.client, token=self.token_for(subject=tenant.subject)
        )
        with Session(self.scenario.engine) as session:
            return require_ledger_access(
                identity=identity,
                ledger_id=ledger_id or tenant.ledger_id,
                minimum_role="viewer",
                session=session,
                trusted_issuer=identity.issuer,
            )


@pytest.fixture
def allocation_setup(category_http_setup: HTTPSetup) -> Iterator[AllocationSetup]:
    scenario, pair, client, token_for = category_http_setup
    with transactions(scenario) as facts, allocations_owned(scenario) as ownership:
        parents: dict[str, UUID] = {}
        categories: dict[str, tuple[UUID, ...]] = {}
        ledgers = {
            "a": (pair.a.ledger_id, pair.a.user_id),
            "b": (pair.b.ledger_id, pair.b.user_id),
        }
        if pair.shared_ledger_id is not None:
            ledgers["shared"] = (pair.shared_ledger_id, pair.a.user_id)
        for actor, (ledger, creator) in ledgers.items():
            parents[actor] = facts.commit_transaction(
                ledger_id=ledger,
                created_by_user_id=creator,
                direction=TransactionDirection.OUTFLOW,
                transaction_kind=TransactionKind.PURCHASE,
                amount=Decimal("682.1723"),
                currency="USD",
                occurred_on=date(2026, 1, 2),
                merchant_display_name="Private allocation merchant",
                notes="Private allocation history",
            )
            with scenario.engine.begin() as connection:
                scopes: tuple[Literal["both", "outflow", "inflow"], ...] = (
                    "both",
                    "both",
                    "outflow",
                    "inflow",
                    "both",
                )
                categories[actor] = tuple(
                    scenario.insert_category(
                        connection,
                        ledger_id=ledger,
                        name=(
                            "Unclassified"
                            if index == 4
                            else f"Private category {index}"
                        ),
                        direction_scope=scope,
                        is_system=index == 4,
                    )
                    for index, scope in enumerate(scopes)
                )
        yield AllocationSetup(
            scenario, pair, client, token_for, facts, ownership, parents, categories
        )


def configure_owner(connection: Any) -> None:
    connection.exec_driver_sql(
        "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE"
    )
    connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    connection.exec_driver_sql("SET LOCAL lock_timeout='5s'")
    connection.exec_driver_sql("SET LOCAL statement_timeout='10s'")


def commit_replacement(
    setup: AllocationSetup, desired: tuple[AllocationInput, ...], *, actor: str = "a"
) -> AllocationSetResult:
    from app.transactions.allocations import replace_allocations_in_transaction

    access = setup.access(actor)
    with setup.scenario.engine.begin() as connection:
        configure_owner(connection)
        previous = set(
            connection.scalars(
                select(TransactionAllocation.id).where(
                    TransactionAllocation.ledger_id == access.ledger_id,
                    TransactionAllocation.transaction_id == setup.parents[actor],
                )
            )
        )
        provisional = replace_allocations_in_transaction(
            access=access,
            connection=connection,
            transaction_id=setup.parents[actor],
            allocations=desired,
        )
    # Retained rows do not transfer ownership. Provisional IDs are not recorded
    # until the owner context has ended with an acknowledged outer commit.
    setup.ownership.record_committed_creations(
        ids=tuple(row.id for row in provisional.allocations if row.id not in previous)
    )
    return provisional
