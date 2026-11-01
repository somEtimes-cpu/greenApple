"""Private personalization input, not a security audit payload."""

from datetime import datetime
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CorrectionEvent(Base):
    __tablename__ = "correction_events"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('transaction', 'transaction_item')",
            name="ck_correction_events_entity_type",
        ),
        Index(
            "ix_correction_events_ledger_entity",
            "ledger_id",
            "entity_type",
            "entity_id",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="NO ACTION")
    )
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[UUID] = mapped_column(Uuid)
    field_name: Mapped[str] = mapped_column(String(128))
    previous_value: Mapped[JsonValue] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"),
        nullable=True,
    )
    corrected_value: Mapped[JsonValue] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False
    )
    context_json: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return "<private correction event>"
