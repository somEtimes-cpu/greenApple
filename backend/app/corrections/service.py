"""Canonical transaction changes and ledger-scoped, caller-owned persistence."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Context, Decimal, localcontext
from typing import Literal
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import Connection, insert, select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.categories.defaults import SYSTEM_FALLBACK
from app.models import Category, CorrectionEvent
from app.proposals.semantic_contracts import AllocationCandidate, TransactionCandidate
from app.transactions.contracts import (
    ManualAllocationInput,
    PublicAllocation,
    TransactionCreate,
    TransactionDetail,
    normalize_notes,
)

FIELDS = (
    "occurred_on",
    "merchant_display_name",
    "direction",
    "amount",
    "currency",
    "payment_method_id",
    "notes",
    "allocations",
)


@dataclass(frozen=True)
class FieldChange:
    field_name: str
    previous_value: JsonValue = field(repr=False)
    corrected_value: JsonValue = field(repr=False)


def _money(value: Decimal | str | None) -> str | None:
    if value is None:
        return None
    amount = Decimal(value)
    with localcontext(Context(prec=19)):
        return format(
            (amount.copy_abs() if amount.is_zero() else amount).quantize(
                Decimal("0.0001")
            ),
            "f",
        )


def canonical_transaction(
    transaction: TransactionCandidate | TransactionCreate | TransactionDetail,
    *,
    allocations: Sequence[
        AllocationCandidate | ManualAllocationInput | PublicAllocation
    ],
    unclassified_id: UUID | None,
) -> dict[str, JsonValue]:
    """Inputs have passed their owner validation; preserve unknown proposal facts."""
    ordered = sorted(
        (
            (
                None if item.category_id == unclassified_id else item.category_id,
                item.amount,
            )
            for item in allocations
        ),
        key=lambda item: (
            str(item[0]) if item[0] is not None else "",
            Decimal(item[1]),
        ),
    )
    return {
        "occurred_on": transaction.occurred_on.isoformat()
        if transaction.occurred_on
        else None,
        "merchant_display_name": transaction.merchant_display_name.strip()
        if transaction.merchant_display_name is not None
        else None,
        "direction": transaction.direction,
        "amount": _money(transaction.amount),
        "currency": transaction.currency,
        "payment_method_id": str(transaction.payment_method_id)
        if transaction.payment_method_id
        else None,
        "notes": normalize_notes(transaction.notes)
        if transaction.notes is not None
        else None,
        "allocations": [
            {
                "category_id": str(key) if key is not None else None,
                "amount": _money(amount),
            }
            for key, amount in ordered
        ],
    }


def diff_corrections(
    before: Mapping[str, JsonValue], after: Mapping[str, JsonValue]
) -> list[FieldChange]:
    return [
        FieldChange(name, before[name], after[name])
        for name in FIELDS
        if before[name] != after[name]
    ]


def unclassified_category_id(
    *, connection: Connection, access: LedgerAccess
) -> UUID | None:
    return connection.scalar(
        select(Category.id).where(
            Category.ledger_id == access.ledger_id,
            Category.is_system,
            Category.name == SYSTEM_FALLBACK[0],
        )
    )


def record_corrections(
    *,
    connection: Connection,
    access: LedgerAccess,
    entity_id: UUID,
    changes: Sequence[FieldChange],
    context: dict[str, JsonValue],
    entity_type: Literal["transaction", "transaction_item"] = "transaction",
) -> None:
    """Caller holds the authorized entity lock and owns commit/rollback."""
    require_minimum_role(access=access, minimum_role="editor")
    for change in changes:
        connection.execute(
            insert(CorrectionEvent).values(
                id=uuid4(),
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                entity_type=entity_type,
                entity_id=entity_id,
                field_name=change.field_name,
                previous_value=change.previous_value,
                corrected_value=change.corrected_value,
                context_json=context,
            )
        )


def record_item_category_corrections(
    *,
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    changes: Sequence[tuple[UUID, UUID | None, UUID | None]],
) -> None:
    """Batch changed item categories inside the caller's locked parent transaction."""
    require_minimum_role(access=access, minimum_role="editor")
    rows = [
        dict(
            id=uuid4(),
            ledger_id=access.ledger_id,
            user_id=access.user_id,
            entity_type="transaction_item",
            entity_id=item_id,
            field_name="category_id",
            previous_value=str(before) if before is not None else None,
            corrected_value=str(after) if after is not None else None,
            context_json={
                "source": "item_confirmation",
                "transaction_id": str(transaction_id),
            },
        )
        for item_id, before, after in changes
        if before != after
    ]
    if rows:
        connection.execute(insert(CorrectionEvent), rows)


def list_correction_events_for_ledger(
    *,
    access: LedgerAccess,
    session: Session,
    entity_type: Literal["transaction", "transaction_item"],
    entity_id: UUID,
    limit: int = 100,
    after_id: UUID | None = None,
) -> list[CorrectionEvent]:
    """Bounded UUID-ordered pages; the cursor never grants authority."""
    require_minimum_role(access=access, minimum_role="viewer")
    if (
        entity_type not in {"transaction", "transaction_item"}
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid correction query")
    query = select(CorrectionEvent).where(
        CorrectionEvent.ledger_id == access.ledger_id,
        CorrectionEvent.entity_type == entity_type,
        CorrectionEvent.entity_id == entity_id,
    )
    if after_id is not None:
        query = query.where(CorrectionEvent.id > after_id)
    return list(session.scalars(query.order_by(CorrectionEvent.id).limit(limit)))
