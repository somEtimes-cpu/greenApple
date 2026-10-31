"""Exact merchant identity; callers own authorization and commit/rollback."""

import unicodedata
from uuid import UUID, uuid4

from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from app.models import Merchant


def normalize_merchant_name(display_name: str | None) -> str | None:
    if display_name is None:
        return None
    return (
        " ".join(unicodedata.normalize("NFKC", display_name).casefold().split()) or None
    )


def get_or_create_merchant_for_ledger(
    *, connection: Connection, ledger_id: UUID, display_name: str | None
) -> tuple[UUID | None, bool]:
    """Return identity and whether inserted; caller holds the authorized write scope."""
    normalized = normalize_merchant_name(display_name)
    if normalized is None:
        return None, False
    assert display_name is not None
    inserted = connection.scalar(
        insert(Merchant)
        .values(
            id=uuid4(),
            ledger_id=ledger_id,
            canonical_name=display_name.strip(),
            normalized_name=normalized,
        )
        .on_conflict_do_nothing(index_elements=["ledger_id", "normalized_name"])
        .returning(Merchant.id)
    )
    merchant_id = connection.execute(
        select(Merchant.id).where(
            Merchant.ledger_id == ledger_id, Merchant.normalized_name == normalized
        )
    ).scalar_one()
    return merchant_id, inserted is not None
