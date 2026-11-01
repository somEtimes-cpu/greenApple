"""Recompute agreement from distinct confirmed items for only affected concepts."""

from uuid import uuid4

from sqlalchemy import Connection, case, delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.merchants.items import mapping_confidence
from app.models import Category
from app.models import TransactionItem as Item
from app.models import UserCategoryPreference as Preference


def learn_category_preferences(
    *, connection: Connection, access: LedgerAccess, concepts: set[str]
) -> None:
    """Caller holds ledger lock and has applied effective item confirmations."""
    require_minimum_role(access=access, minimum_role="editor")
    if not concepts:
        return
    explicit = set(
        connection.scalars(
            select(Preference.concept_key).where(
                Preference.ledger_id == access.ledger_id,
                Preference.concept_key.in_(concepts),
                Preference.source == "user",
            )
        )
    )
    concepts -= explicit
    if not concepts:
        return
    order = (Item.updated_at.desc(), Item.id.desc())
    ranked = (
        select(
            Item.concept_key,
            Item.category_id,
            func.first_value(Item.category_id)
            .over(partition_by=Item.concept_key, order_by=order)
            .label("latest_category"),
            func.row_number()
            .over(partition_by=Item.concept_key, order_by=order)
            .label("position"),
        )
        .where(
            Item.ledger_id == access.ledger_id,
            Item.concept_key.in_(concepts),
            Item.user_confirmed,
        )
        .subquery()
    )
    streaks = (
        select(
            ranked.c.concept_key,
            ranked.c.latest_category,
            func.coalesce(
                func.min(
                    case(
                        (
                            ranked.c.category_id.is_distinct_from(
                                ranked.c.latest_category
                            ),
                            ranked.c.position - 1,
                        )
                    )
                ),
                func.count(),
            ).label("agreeing"),
        )
        .group_by(ranked.c.concept_key, ranked.c.latest_category)
        .subquery()
    )
    eligible = list(
        connection.execute(
            select(streaks)
            .join(Category, Category.id == streaks.c.latest_category)
            .where(
                Category.ledger_id == access.ledger_id,
                Category.is_active,
                Category.direction_scope.in_(("outflow", "both")),
                streaks.c.agreeing >= 3,
            )
        ).mappings()
    )
    connection.execute(
        delete(Preference).where(
            Preference.ledger_id == access.ledger_id,
            Preference.concept_key.in_(
                concepts - {row["concept_key"] for row in eligible}
            ),
            Preference.source == "learned",
        )
    )
    if not eligible:
        return
    statement = insert(Preference).values(
        [
            dict(
                id=uuid4(),
                ledger_id=access.ledger_id,
                concept_key=row["concept_key"],
                preferred_category_id=row["latest_category"],
                source="learned",
                confidence=mapping_confidence(row["agreeing"]),
                observation_count=row["agreeing"],
                created_by_user_id=None,
            )
            for row in eligible
        ]
    )
    connection.execute(
        statement.on_conflict_do_update(
            constraint="uq_category_preferences_concept",
            set_=dict(
                preferred_category_id=statement.excluded.preferred_category_id,
                confidence=statement.excluded.confidence,
                observation_count=statement.excluded.observation_count,
                updated_at=func.statement_timestamp(),
            ),
            where=Preference.source == "learned",
        )
    )
