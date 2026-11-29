from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class TransactionItem(Base):
    __tablename__ = "transaction_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_items_ledger_transaction",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_transaction_items_ledger_category",
            ondelete="NO ACTION",
        ),
        UniqueConstraint(
            "ledger_id",
            "transaction_id",
            "item_order",
            name="uq_transaction_items_ledger_transaction_order",
        ),
        Index("ix_transaction_items_ledger_category", "ledger_id", "category_id"),
        CheckConstraint(
            "concept_key IS NULL OR length(concept_key) BETWEEN 1 AND 64",
            name="ck_transaction_items_concept",
        ),
        Index(
            "ix_transaction_items_concept_confirmation",
            "ledger_id",
            "concept_key",
            "updated_at",
            "id",
            postgresql_where=text("user_confirmed"),
        ),
        CheckConstraint("item_order >= 0", name="ck_transaction_items_order"),
        *(
            CheckConstraint(
                f"{field} >= 0 AND {field} <= 999999999999999.9999",
                name=f"ck_transaction_items_{field}",
            )
            for field in ("quantity", "unit_price", "total_amount")
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_transaction_items_confidence",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    transaction_id: Mapped[UUID] = mapped_column(Uuid)
    item_order: Mapped[int] = mapped_column(Integer)
    raw_description: Mapped[str] = mapped_column(Text)
    # The model's readable name; raw_description keeps the receipt's own text.
    display_name: Mapped[str | None] = mapped_column(String(120))
    concept_key: Mapped[str | None] = mapped_column(String(64))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(19, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(19, 4))
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(19, 4))
    category_id: Mapped[UUID | None] = mapped_column(Uuid)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    user_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TransactionItemSource(Base):
    __tablename__ = "transaction_item_sources"
    __table_args__ = (
        CheckConstraint("page_index >= 0", name="ck_transaction_item_sources_page"),
        CheckConstraint(
            "extraction_confidence >= 0 AND extraction_confidence <= 1",
            name="ck_transaction_item_sources_confidence",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    transaction_item_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("transaction_items.id", ondelete="NO ACTION"), index=True
    )
    evidence_file_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("evidence_files.id", ondelete="NO ACTION"), index=True
    )
    page_index: Mapped[int | None] = mapped_column(Integer)
    bounding_box: Mapped[list[str] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    raw_text: Mapped[str | None] = mapped_column(Text)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
