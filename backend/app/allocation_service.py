"""Caller-owned, exactly balanced whole-set replacement; no committing wrapper.

The caller establishes the documented PostgreSQL transaction before resource SQL,
locks a parent before editing it, lets every failure escape that outer transaction,
and publishes/registers creations only after acknowledged commit. A successful
return is provisional. Do not edit parent amount/direction after validation without
another replacement. Arbitrary exception suppression/direct SQL is not protected
by an aggregate trigger or rollback-only framework.
"""

from decimal import Context, Decimal, localcontext
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.pq import TransactionStatus
from pydantic import ValidationError
from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.engine import RowMapping

from app.allocation_contracts import (
    AllocationCategoryIneligible,
    AllocationCategoryNotFound,
    AllocationInput,
    AllocationInvariantError,
    AllocationRecord,
    AllocationSetResult,
    AllocationStateConflict,
    AllocationTotalMismatch,
    AllocationTransactionContractError,
    AllocationTransactionNotFound,
    InvalidAllocationInput,
)
from app.auth.ledger import LedgerAccess, require_minimum_role
from app.categories import SYSTEM_FALLBACK
from app.models import AllocationSource, Category, Transaction, TransactionAllocation

_CONTENT = ("amount", "source", "confidence", "user_confirmed")


def _require_connection(connection: Connection) -> None:
    # All ownership checks precede execute: a newly triggered autobegin cannot
    # establish that the caller supplied a real transaction. Never repair state.
    if (
        connection.closed
        or connection.invalidated
        or connection.dialect.name != "postgresql"
        or connection.dialect.driver != "psycopg"
        or not connection.in_transaction()
        or connection.in_nested_transaction()
    ):
        raise AllocationTransactionContractError
    root = connection.get_transaction()
    driver = connection.connection.driver_connection
    if (
        root is None
        or not root.is_active
        or not isinstance(driver, psycopg.Connection)
        or driver.autocommit
        or driver.info.transaction_status != TransactionStatus.INTRANS
    ):
        raise AllocationTransactionContractError
    actual = connection.exec_driver_sql(
        "SELECT current_setting('transaction_isolation'), "
        "current_setting('transaction_read_only'), current_setting('TimeZone'), "
        "(SELECT setting FROM pg_settings WHERE name='lock_timeout'), "
        "(SELECT setting FROM pg_settings WHERE name='statement_timeout')"
    ).one()
    if tuple(actual) != ("read committed", "off", "UTC", "5000", "10000"):
        raise AllocationTransactionContractError


def _validate_inputs(
    transaction_id: UUID, allocations: tuple[AllocationInput, ...]
) -> tuple[AllocationInput, ...]:
    if type(transaction_id) is not UUID or type(allocations) is not tuple:
        raise InvalidAllocationInput
    valid: tuple[AllocationInput, ...] | None = None
    try:
        valid = tuple(AllocationInput.model_validate(row) for row in allocations)
    except ValidationError:
        pass
    # Do not retain the raw Pydantic exception as cause/context/arguments.
    if valid is None or len({row.category_id for row in valid}) != len(valid):
        raise InvalidAllocationInput
    return valid


def _lock_parent(connection: Connection, access: LedgerAccess, key: UUID) -> RowMapping:
    parent = (
        connection.execute(
            select(Transaction)
            .where(Transaction.ledger_id == access.ledger_id, Transaction.id == key)
            .with_for_update(of=Transaction)
        )
        .mappings()
        .one_or_none()
    )
    if parent is None:
        raise AllocationTransactionNotFound
    return parent


def _load_set(
    connection: Connection, access: LedgerAccess, key: UUID
) -> list[RowMapping]:
    return list(
        connection.execute(
            select(TransactionAllocation)
            .where(
                TransactionAllocation.ledger_id == access.ledger_id,
                TransactionAllocation.transaction_id == key,
            )
            .order_by(TransactionAllocation.category_id)
        ).mappings()
    )


def _ordered_inputs(
    allocations: tuple[AllocationInput, ...],
) -> tuple[AllocationInput, ...]:
    return tuple(sorted(allocations, key=lambda row: row.category_id.int))


def _check_category(
    category: RowMapping,
    item: AllocationInput,
    previous: RowMapping | None,
    direction: str,
) -> None:
    name, scope, system, _ = SYSTEM_FALLBACK
    if (
        category["is_system"]
        or category["name"].lower() == name.lower()
        or item.source == AllocationSource.DEFAULT_UNCLASSIFIED
    ):
        if (
            category["name"].lower(),
            category["direction_scope"],
            category["is_system"],
            category["is_active"],
        ) != (name.lower(), scope, system, True):
            raise AllocationStateConflict
    if category["direction_scope"] not in (direction, "both"):
        raise AllocationCategoryIneligible
    if not category["is_active"] and (
        previous is None
        or any(previous[field] != getattr(item, field) for field in _CONTENT)
    ):
        raise AllocationCategoryIneligible


def _require_total(total: Decimal, amount: Decimal, *, stored: bool = False) -> None:
    if total != amount:
        if stored:
            raise AllocationInvariantError
        raise AllocationTotalMismatch


def _check_postcondition(
    stored: list[RowMapping], expected: dict[UUID, dict[str, Any]]
) -> None:
    if {row["category_id"]: dict(row) for row in stored} != expected:
        raise AllocationInvariantError


def replace_allocations_in_transaction(
    *,
    access: LedgerAccess,
    connection: Connection,
    transaction_id: UUID,
    allocations: tuple[AllocationInput, ...],
) -> AllocationSetResult:
    """Return a detached provisional set; the outer owner must rollback on failure.

    Locks Transaction FOR UPDATE before completing one Category FOR SHARE query
    at a time in ascending UUID order. No transaction lifecycle/settings mutation,
    retries, second connection, remainder filling, or publication occurs here.
    """
    require_minimum_role(access=access, minimum_role="editor")
    _require_connection(connection)
    desired = _validate_inputs(transaction_id, allocations)
    parent = _lock_parent(connection, access, transaction_id)
    previous = {
        row["category_id"]: row for row in _load_set(connection, access, transaction_id)
    }
    ordered = _ordered_inputs(desired)
    for item in ordered:
        category = (
            connection.execute(
                select(Category)
                .where(
                    Category.ledger_id == access.ledger_id,
                    Category.id == item.category_id,
                )
                .with_for_update(read=True, of=Category)
            )
            .mappings()
            .one_or_none()
        )
        if category is None:
            raise AllocationCategoryNotFound
        _check_category(
            category, item, previous.get(item.category_id), parent["direction"]
        )
    with localcontext(Context(prec=19 + len(str(max(len(desired), 1))))):
        total = sum((row.amount for row in desired), start=Decimal(0))
    _require_total(total, parent["amount"])

    changed = False
    expected: dict[UUID, dict[str, Any]] = {}
    requested = {row.category_id for row in desired}
    for category_id, omitted in previous.items():
        if category_id not in requested:
            connection.execute(
                delete(TransactionAllocation).where(
                    TransactionAllocation.ledger_id == access.ledger_id,
                    TransactionAllocation.transaction_id == transaction_id,
                    TransactionAllocation.id == omitted["id"],
                )
            )
            changed = True
    for item in ordered:
        values = {field: getattr(item, field) for field in _CONTENT}
        old = previous.get(item.category_id)
        if old is None:
            row = (
                connection.execute(
                    insert(TransactionAllocation)
                    .values(
                        id=uuid4(),
                        ledger_id=access.ledger_id,
                        transaction_id=transaction_id,
                        category_id=item.category_id,
                        **values,
                    )
                    .returning(TransactionAllocation)
                )
                .mappings()
                .one()
            )
            changed = True
        elif any(old[field] != values[field] for field in _CONTENT):
            row = (
                connection.execute(
                    update(TransactionAllocation)
                    .where(
                        TransactionAllocation.ledger_id == access.ledger_id,
                        TransactionAllocation.transaction_id == transaction_id,
                        TransactionAllocation.id == old["id"],
                    )
                    .values(**values, updated_at=func.statement_timestamp())
                    .returning(TransactionAllocation)
                )
                .mappings()
                .one()
            )
            changed = True
        else:
            row = old
        expected[item.category_id] = dict(row)
    stored = _load_set(connection, access, transaction_id)
    _check_postcondition(stored, expected)
    stored_total = connection.scalar(
        select(func.sum(TransactionAllocation.amount)).where(
            TransactionAllocation.ledger_id == access.ledger_id,
            TransactionAllocation.transaction_id == transaction_id,
        )
    )
    _require_total(
        Decimal(0) if stored_total is None else stored_total,
        parent["amount"],
        stored=True,
    )
    records = tuple(
        AllocationRecord.model_validate(
            {field: row[field] for field in AllocationRecord.model_fields}
        )
        for row in stored
    )
    return AllocationSetResult(allocations=records, changed=changed)
