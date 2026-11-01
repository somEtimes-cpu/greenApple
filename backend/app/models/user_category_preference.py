"""Explicit or conservatively learned ledger concept preferences."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserCategoryPreference(Base):
    __tablename__ = "user_category_preferences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "preferred_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_category_preferences_ledger_category",
        ),
        UniqueConstraint(
            "ledger_id", "concept_key", name="uq_category_preferences_concept"
        ),
        Index(
            "ix_category_preferences_ledger_category",
            "ledger_id",
            "preferred_category_id",
        ),
        CheckConstraint(
            "source IN ('user', 'learned')", name="ck_category_preferences_source"
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_category_preferences_confidence",
        ),
        CheckConstraint("observation_count >= 0", name="ck_category_preferences_count"),
        CheckConstraint(
            "length(concept_key) BETWEEN 1 AND 64",
            name="ck_category_preferences_concept",
        ),
        CheckConstraint(
            "source <> 'user' OR (confidence = 1 AND created_by_user_id IS NOT NULL)",
            name="ck_category_preferences_user",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("ledgers.id"))
    concept_key: Mapped[str] = mapped_column(String(255))
    preferred_category_id: Mapped[UUID] = mapped_column(Uuid)
    source: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    observation_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
