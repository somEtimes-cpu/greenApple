from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class TransactionEvidence(Base):
    __tablename__ = "transaction_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_evidence_ledger_transaction",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_transaction_evidence_ledger_bundle",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "relation_type IN ('supports')",
            name="ck_transaction_evidence_relation_type",
        ),
        Index("ix_transaction_evidence_bundle", "evidence_bundle_id", "transaction_id"),
        Index(
            "ix_transaction_evidence_attach_order",
            "ledger_id",
            "transaction_id",
            "created_at",
            "evidence_bundle_id",
        ),
    )

    transaction_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_bundle_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    relation_type: Mapped[str] = mapped_column(
        String(32), server_default=text("'supports'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
