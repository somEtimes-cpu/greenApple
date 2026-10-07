from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.transaction_amount import TransactionAmount


class AllocationSource(StrEnum):
    USER = "user"
    MODEL = "model"
    LEARNED_RULE = "learned_rule"
    ITEM_ROLLUP = "item_rollup"
    DEFAULT_UNCLASSIFIED = "default_unclassified"


class TransactionAllocation(Base):
    __tablename__ = "transaction_allocations"
    __table_args__ = (
        CheckConstraint(
            "amount > 0 AND amount <= 999999999999999.9999",
            name="ck_transaction_allocations_amount_bounds",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_transaction_allocations_confidence_bounds",
        ),
        ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_transaction_allocations_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_allocations_ledger_transaction",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_transaction_allocations_ledger_category",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
        Index(
            "ux_transaction_allocations_ledger_transaction_category",
            "ledger_id",
            "transaction_id",
            "category_id",
            unique=True,
        ),
        Index("ix_transaction_allocations_ledger_category", "ledger_id", "category_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    transaction_id: Mapped[UUID] = mapped_column(Uuid)
    category_id: Mapped[UUID] = mapped_column(Uuid)
    amount: Mapped[Decimal] = mapped_column(TransactionAmount())
    source: Mapped[AllocationSource] = mapped_column(
        Enum(
            AllocationSource,
            values_callable=lambda values: [v.value for v in values],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=32,
            name="ck_transaction_allocations_source",
        )
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    user_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
