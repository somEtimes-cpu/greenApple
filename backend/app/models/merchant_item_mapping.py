"""Private exact descriptor preferences, learned only from explicit confirmation."""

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
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MerchantItemMapping(Base):
    __tablename__ = "merchant_item_mappings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "merchant_id"],
            ["merchants.ledger_id", "merchants.id"],
            name="fk_item_mappings_ledger_merchant",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "preferred_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_item_mappings_ledger_category",
            ondelete="NO ACTION",
        ),
        UniqueConstraint(
            "ledger_id",
            "merchant_id",
            "descriptor_digest",
            name="uq_item_mappings_ledger_merchant_descriptor",
        ),
        Index("ix_item_mappings_ledger_category", "ledger_id", "preferred_category_id"),
        CheckConstraint(
            "observation_count >= 1 AND correction_count >= 0 "
            "AND correction_count < observation_count "
            "AND agreeing_observation_count >= 1 "
            "AND agreeing_observation_count <= observation_count - correction_count",
            name="ck_item_mappings_counts",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_item_mappings_confidence"
        ),
        CheckConstraint(
            "length(normalized_descriptor_key) > 0", name="ck_item_mappings_key"
        ),
        CheckConstraint(
            "descriptor_digest = encode(sha256(convert_to("
            "normalized_descriptor_key, 'UTF8')), 'hex')",
            name="ck_item_mappings_digest",
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    merchant_id: Mapped[UUID] = mapped_column(Uuid)
    normalized_descriptor_key: Mapped[str] = mapped_column(Text)
    descriptor_digest: Mapped[str] = mapped_column(String(64))
    raw_descriptor_example: Mapped[str | None] = mapped_column(Text)
    preferred_category_id: Mapped[UUID | None] = mapped_column(Uuid)
    observation_count: Mapped[int] = mapped_column(Integer, server_default="1")
    correction_count: Mapped[int] = mapped_column(Integer, server_default="0")
    agreeing_observation_count: Mapped[int] = mapped_column(Integer, server_default="1")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
