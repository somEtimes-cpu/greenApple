"""Optional enrichment saved only by the locked pending-accept path."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, insert, select

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.models import Category, EvidenceFile, TransactionItem, TransactionItemSource
from app.proposals.semantic_contracts import ProposedItem


def save_proposal_items(
    *,
    connection: Connection,
    access: LedgerAccess,
    transaction_id: UUID,
    bundle_id: UUID | None,
    items: Sequence[ProposedItem],
) -> list[UUID]:
    """Caller validated items and owns the authorized transaction and bundle lock."""
    require_minimum_role(access=access, minimum_role="editor")
    if not items:
        return []
    categories = set(
        connection.scalars(
            select(Category.id)
            .where(
                Category.ledger_id == access.ledger_id,
                Category.is_active,
                Category.id.in_(
                    {item.category_id for item in items if item.category_id}
                ),
            )
            .with_for_update(read=True)
        )
    )
    files = (
        {
            str(key): key
            for key in connection.scalars(
                select(EvidenceFile.id).where(
                    EvidenceFile.ledger_id == access.ledger_id,
                    EvidenceFile.evidence_bundle_id == bundle_id,
                )
            )
        }
        if bundle_id is not None
        else {}
    )
    item_rows: list[dict[str, Any]] = []
    source_rows: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        item_id = uuid4()
        item_rows.append(
            dict(
                id=item_id,
                ledger_id=access.ledger_id,
                transaction_id=transaction_id,
                item_order=index,
                raw_description=item.description,
                display_name=item.display_name,
                concept_key=item.concept_key,
                quantity=item.quantity,
                unit_price=item.unit_price,
                total_amount=item.total_amount,
                category_id=item.category_id
                if item.category_id in categories
                else None,
                confidence=item.confidence,
                user_confirmed=False,
            )
        )
        for source in item.sources:
            file_id = files.get(source.evidence_file_id.lower())
            if file_id is None:
                continue
            source_rows.append(
                dict(
                    id=uuid4(),
                    transaction_item_id=item_id,
                    evidence_file_id=file_id,
                    # ExtractedItemSource has a line index, not a page index.
                    page_index=None,
                    bounding_box=source.model_dump(mode="json")["bounding_box"],
                    raw_text=source.raw_text,
                    extraction_confidence=source.confidence,
                )
            )
    connection.execute(insert(TransactionItem), item_rows)
    if source_rows:
        connection.execute(insert(TransactionItemSource), source_rows)
    return [row["id"] for row in item_rows]
