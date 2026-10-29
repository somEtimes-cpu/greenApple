"""Evaluation observations cannot own or modify financial facts."""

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
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DecisionShadowResult(Base):
    __tablename__ = "decision_shadow_results"
    __table_args__ = (
        UniqueConstraint("proposal_id", name="uq_decision_shadow_proposal"),
        ForeignKeyConstraint(
            ["ledger_id", "proposal_id"],
            ["transaction_proposals.ledger_id", "transaction_proposals.id"],
            name="fk_decision_shadow_ledger_proposal",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "choice_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_decision_shadow_ledger_category",
        ),
        CheckConstraint(
            "status IN ('ok', 'skipped', 'failed')", name="ck_decision_shadow_status"
        ),
        CheckConstraint(
            "options_count BETWEEN 0 AND 50", name="ck_decision_shadow_options"
        ),
        CheckConstraint("latency_ms >= 0", name="ck_decision_shadow_latency"),
        CheckConstraint(
            "input_tokens BETWEEN 0 AND 2147483647", name="ck_decision_shadow_tokens"
        ),
        CheckConstraint("cost >= 0 AND cost < 1000000", name="ck_decision_shadow_cost"),
        CheckConstraint(
            "probability BETWEEN 0 AND 1", name="ck_decision_shadow_probability"
        ),
        CheckConstraint(
            "confidence BETWEEN 0 AND 1", name="ck_decision_shadow_confidence"
        ),
        CheckConstraint(
            "(status = 'ok' AND choice_category_id IS NOT NULL "
            "AND probability IS NOT NULL "
            "AND confidence IS NOT NULL AND input_tokens IS NOT NULL "
            "AND cost IS NOT NULL "
            "AND options_count >= 2) OR (status <> 'ok' AND choice_category_id IS NULL "
            "AND probability IS NULL AND confidence IS NULL)",
            name="ck_decision_shadow_result",
        ),
        Index("ix_decision_shadow_ledger_id", "ledger_id", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("ledgers.id"))
    proposal_id: Mapped[UUID] = mapped_column(Uuid)
    model: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(16))
    choice_category_id: Mapped[UUID | None] = mapped_column(Uuid)
    probability: Mapped[Decimal | None] = mapped_column(Numeric(19, 18))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(19, 18))
    options_count: Mapped[int] = mapped_column(Integer)
    truncated: Mapped[bool] = mapped_column(Boolean)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(24, 18))
    latency_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
