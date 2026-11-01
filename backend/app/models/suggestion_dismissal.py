from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SuggestionDismissal(Base):
    __tablename__ = "suggestion_dismissals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_suggestion_dismissals_source",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "candidate_transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_suggestion_dismissals_transaction",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "candidate_group_id"],
            ["reimbursement_groups.ledger_id", "reimbursement_groups.id"],
            name="fk_suggestion_dismissals_group",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(kind IN ('refund', 'forgotten_expense') AND "
            "candidate_transaction_id IS NOT NULL AND candidate_group_id IS NULL "
            "AND candidate_id = candidate_transaction_id "
            "AND candidate_id <> transaction_id) OR "
            "(kind = 'reimbursement_group' AND candidate_group_id IS NOT NULL "
            "AND candidate_transaction_id IS NULL "
            "AND candidate_id = candidate_group_id)",
            name="ck_suggestion_dismissals_target",
        ),
        UniqueConstraint(
            "ledger_id",
            "transaction_id",
            "kind",
            "candidate_id",
            name="uq_suggestion_dismissals_candidate",
        ),
        Index(
            "ix_suggestion_dismissals_transaction",
            "ledger_id",
            "candidate_transaction_id",
        ),
        Index("ix_suggestion_dismissals_group", "ledger_id", "candidate_group_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("ledgers.id"))
    transaction_id: Mapped[UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(32))
    candidate_id: Mapped[UUID] = mapped_column(Uuid)
    candidate_transaction_id: Mapped[UUID | None] = mapped_column(Uuid)
    candidate_group_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
