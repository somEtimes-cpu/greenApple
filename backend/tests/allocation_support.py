"""Allocation-local exact snapshots/commit ownership. No product responsibilities.

PYTEST_DONT_REWRITE
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, delete, select
from tenant_support import TenantScenario

from app.models import (
    Category,
    Ledger,
    LedgerMembership,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
    User,
)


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
