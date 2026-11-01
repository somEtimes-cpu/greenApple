"""Exact, explicit item observations; no model inference or proposal reads."""

from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from hashlib import sha256
from typing import Any, NamedTuple
from uuid import UUID, uuid4

from sqlalchemy import Connection, bindparam, func, insert, select, update

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.merchants.service import normalize_merchant_name
from app.models import Category, Merchant, MerchantItemMapping
from app.transactions.contracts import TransactionStateConflict


class ExactItemMapping(NamedTuple):
    descriptor: str
    category_id: UUID
    observation_count: int
    confidence: Decimal


def exact_item_mappings(
    *,
    connection: Connection,
    access: LedgerAccess,
    merchant_name: str | None,
    descriptions: Sequence[str],
) -> list[ExactItemMapping]:
    """Read at most 500 exact keys; digest indexing never substitutes for equality."""
    require_minimum_role(access=access, minimum_role="viewer")
    if len(descriptions) > 500:
        raise ValueError("Too many item descriptions")
    merchant_key = normalize_merchant_name(merchant_name)
    keys = {key for value in descriptions if (key := normalize_merchant_name(value))}
    if not merchant_key or not keys:
        return []
    digests = [sha256(key.encode("utf-8")).hexdigest() for key in keys]
    rows = connection.execute(
        select(
            MerchantItemMapping.normalized_descriptor_key,
            MerchantItemMapping.preferred_category_id,
            MerchantItemMapping.observation_count,
            MerchantItemMapping.confidence,
        )
        .join(
            Merchant,
            (Merchant.id == MerchantItemMapping.merchant_id)
            & (Merchant.ledger_id == MerchantItemMapping.ledger_id),
        )
        .join(
            Category,
            (Category.id == MerchantItemMapping.preferred_category_id)
            & (Category.ledger_id == MerchantItemMapping.ledger_id),
        )
        .where(
            MerchantItemMapping.ledger_id == access.ledger_id,
            Merchant.ledger_id == access.ledger_id,
            Merchant.normalized_name == merchant_key,
            MerchantItemMapping.descriptor_digest.in_(digests),
            Category.is_active,
        )
        .order_by(
            MerchantItemMapping.confidence.desc(),
            MerchantItemMapping.observation_count.desc(),
            MerchantItemMapping.id,
        )
        .limit(500)
    )
    return [ExactItemMapping(*row) for row in rows if row[0] in keys]


def mapping_confidence(agreeing_observation_count: int) -> Decimal:
    if agreeing_observation_count < 1:
        raise ValueError("At least one confirmation required")
    with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
        count = Decimal(agreeing_observation_count)
        return (count / (count + 1)).quantize(Decimal("0.0001"))


def learn_confirmed_items(
    *,
    connection: Connection,
    access: LedgerAccess,
    merchant_id: UUID,
    observations: Sequence[tuple[str, UUID | None]],
) -> None:
    """Caller confirmed items in the same transaction; bound by proposal's 500 items."""
    require_minimum_role(access=access, minimum_role="editor")
    normalized = [
        (key, description, category)
        for description, category in observations
        if (key := normalize_merchant_name(description)) is not None
    ]
    if not normalized:
        return
    # NO KEY UPDATE serializes learners without deadlocking transaction FK KEY SHARE.
    connection.execute(
        select(Merchant.id)
        .where(Merchant.ledger_id == access.ledger_id, Merchant.id == merchant_id)
        .with_for_update(key_share=True)
    ).scalar_one()
    digests = {key: sha256(key.encode("utf-8")).hexdigest() for key, _, _ in normalized}
    requested_keys = {digest: key for key, digest in digests.items()}
    if len(requested_keys) != len(digests):
        raise TransactionStateConflict
    mappings = {
        row["normalized_descriptor_key"]: dict(row)
        for row in connection.execute(
            select(MerchantItemMapping).where(
                MerchantItemMapping.ledger_id == access.ledger_id,
                MerchantItemMapping.merchant_id == merchant_id,
                MerchantItemMapping.descriptor_digest.in_(requested_keys),
            )
        ).mappings()
    }
    if any(
        requested_keys[row["descriptor_digest"]] != key for key, row in mappings.items()
    ):
        raise TransactionStateConflict
    existing = set(mappings)
    for key, raw, category in normalized:
        if key not in mappings:
            mappings[key] = {
                "id": uuid4(),
                "ledger_id": access.ledger_id,
                "merchant_id": merchant_id,
                "normalized_descriptor_key": key,
                "descriptor_digest": digests[key],
                "raw_descriptor_example": raw,
                "preferred_category_id": category,
                "observation_count": 1,
                "correction_count": 0,
                "agreeing_observation_count": 1,
            }
        else:
            row = mappings[key]
            row["observation_count"] += 1
            if row["preferred_category_id"] == category:
                row["agreeing_observation_count"] += 1
            else:
                row["correction_count"] += 1
                row["agreeing_observation_count"] = 1
                row["preferred_category_id"] = category
        mappings[key]["confidence"] = mapping_confidence(
            mappings[key]["agreeing_observation_count"]
        )
    new_rows = [row for key, row in mappings.items() if key not in existing]
    if new_rows:
        connection.execute(
            insert(MerchantItemMapping).values(
                first_seen_at=func.statement_timestamp(),
                last_seen_at=func.statement_timestamp(),
            ),
            new_rows,
        )
    changed_rows: list[dict[str, Any]] = [
        {
            "mapping_id": row["id"],
            "chosen_category": row["preferred_category_id"],
            "observations": row["observation_count"],
            "corrections": row["correction_count"],
            "agreeing": row["agreeing_observation_count"],
            "new_confidence": row["confidence"],
        }
        for key, row in mappings.items()
        if key in existing
    ]
    if changed_rows:
        connection.execute(
            update(MerchantItemMapping)
            .where(
                MerchantItemMapping.ledger_id == access.ledger_id,
                MerchantItemMapping.merchant_id == merchant_id,
                MerchantItemMapping.id == bindparam("mapping_id"),
            )
            .values(
                preferred_category_id=bindparam("chosen_category"),
                observation_count=bindparam("observations"),
                correction_count=bindparam("corrections"),
                agreeing_observation_count=bindparam("agreeing"),
                confidence=bindparam("new_confidence"),
                last_seen_at=func.statement_timestamp(),
            ),
            changed_rows,
        )
