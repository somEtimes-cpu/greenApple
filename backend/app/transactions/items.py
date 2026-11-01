"""Saved item enrichment; the caller owns the parent lock and commit boundary."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import Connection, bindparam, func, select, update

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.category_preferences.learning import learn_category_preferences
from app.corrections.service import record_item_category_corrections
from app.merchants.items import learn_confirmed_items
from app.models import Category, TransactionItem
from app.transactions.contracts import (
    InvalidTransactionRequest,
    PublicTransactionItem,
    TransactionNotFound,
)


def list_transaction_items(
    *, connection: Connection, access: LedgerAccess, transaction_id: UUID
) -> list[PublicTransactionItem]:
    require_minimum_role(access=access, minimum_role="viewer")
    rows = connection.execute(
        select(TransactionItem)
        .where(
            TransactionItem.ledger_id == access.ledger_id,
            TransactionItem.transaction_id == transaction_id,
        )
        .order_by(TransactionItem.item_order)
    ).mappings()
    return [
        PublicTransactionItem.model_validate(
            {
                name: (
                    format(row[name], ".4f")
                    if name in {"quantity", "unit_price", "total_amount"}
                    and row[name] is not None
                    else row[name]
                )
                for name in PublicTransactionItem.model_fields
            }
        )
        for row in rows
    ]


def confirm_items_in_transaction(
    *,
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    merchant_id: UUID | None,
    confirmations: Mapping[UUID, UUID | None],
) -> bool:
    """Confirm only requested items; caller has locked a non-voided parent."""
    require_minimum_role(access=access, minimum_role="editor")
    if not confirmations:
        return False
    category_ids = {key for key in confirmations.values() if key is not None}
    active = set(
        connection.scalars(
            select(Category.id)
            .where(
                Category.ledger_id == access.ledger_id,
                Category.id.in_(category_ids),
                Category.is_active,
            )
            .order_by(Category.id)
            .with_for_update(read=True)
        )
    )
    if active != category_ids:
        raise InvalidTransactionRequest
    rows = list(
        connection.execute(
            select(TransactionItem)
            .where(
                TransactionItem.ledger_id == access.ledger_id,
                TransactionItem.transaction_id == transaction_id,
                TransactionItem.id.in_(confirmations),
            )
            .order_by(TransactionItem.item_order)
            .with_for_update()
        ).mappings()
    )
    if len(rows) != len(confirmations):
        raise TransactionNotFound
    changed = [
        row
        for row in rows
        if not row["user_confirmed"] or row["category_id"] != confirmations[row["id"]]
    ]
    if not changed:
        return False
    connection.execute(
        update(TransactionItem)
        .where(
            TransactionItem.ledger_id == access.ledger_id,
            TransactionItem.transaction_id == transaction_id,
            TransactionItem.id == bindparam("item_key"),
        )
        .values(
            category_id=bindparam("chosen_category"),
            user_confirmed=True,
            updated_at=func.statement_timestamp(),
        ),
        [
            {"item_key": row["id"], "chosen_category": confirmations[row["id"]]}
            for row in changed
        ],
    )
    record_item_category_corrections(
        connection=connection,
        access=access,
        transaction_id=transaction_id,
        changes=[
            (row["id"], row["category_id"], confirmations[row["id"]]) for row in changed
        ],
    )
    if merchant_id is not None:
        learn_confirmed_items(
            connection=connection,
            access=access,
            merchant_id=merchant_id,
            observations=[
                (row["raw_description"], confirmations[row["id"]]) for row in changed
            ],
        )
    learn_category_preferences(
        connection=connection,
        access=access,
        concepts={
            row["concept_key"] for row in changed if row["concept_key"] is not None
        },
    )
    return True
