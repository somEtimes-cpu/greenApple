from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.transaction_amount import TransactionAmount


class TransactionRelation(Base):
    __tablename__ = "transaction_relations"
    __table_args__ = (
        *(
            ForeignKeyConstraint(
                ["ledger_id", f"{side}_transaction_id"],
                ["transactions.ledger_id", "transactions.id"],
                name=f"fk_transaction_relations_ledger_{side}",
                ondelete="NO ACTION",
            )
            for side in ("from", "to")
        ),
        UniqueConstraint(
            "ledger_id",
            "from_transaction_id",
            "to_transaction_id",
            "relation_type",
            name="uq_transaction_relations_key",
        ),
        CheckConstraint(
            "from_transaction_id <> to_transaction_id",
            name="ck_transaction_relations_distinct",
        ),
        CheckConstraint(
            "relation_type IN ('refund_of', 'reversal_of', "
            "'duplicate_of', 'related_to')",
            name="ck_transaction_relations_type",
        ),
        CheckConstraint(
            "amount > 0 AND amount <= 999999999999999.9999",
            name="ck_transaction_relations_amount",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_transaction_relations_confidence",
        ),
        Index(
            "ix_transaction_relations_from", "ledger_id", "from_transaction_id", "id"
        ),
        Index("ix_transaction_relations_to", "ledger_id", "to_transaction_id", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    from_transaction_id: Mapped[UUID] = mapped_column(Uuid)
    to_transaction_id: Mapped[UUID] = mapped_column(Uuid)
    relation_type: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal | None] = mapped_column(TransactionAmount())
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    user_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="NO ACTION")
    )
