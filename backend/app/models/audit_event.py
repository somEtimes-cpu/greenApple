from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKeyConstraint, Index, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.functions import FunctionElement

from app.db.base import Base


class AuditStatementTimestamp(FunctionElement[datetime]):
    type = DateTime(timezone=True)
    inherit_cache = True


@compiles(AuditStatementTimestamp)
def _statement_timestamp(element: Any, compiler: Any, **kwargs: Any) -> str:
    return "statement_timestamp()"


@compiles(AuditStatementTimestamp, "sqlite")
def _sqlite_timestamp(element: Any, compiler: Any, **kwargs: Any) -> str:
    return "CURRENT_TIMESTAMP"


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_audit_events_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_audit_events_user",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        Index("ix_audit_events_ledger_id", "ledger_id"),
        Index("ix_audit_events_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID | None] = mapped_column(Uuid)
    user_id: Mapped[UUID | None] = mapped_column(Uuid)
    event_type: Mapped[str] = mapped_column(String(128))
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_id: Mapped[UUID | None] = mapped_column(Uuid)
    request_id: Mapped[str | None] = mapped_column(String(128))
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=AuditStatementTimestamp()
    )

    def __repr__(self) -> str:
        return "<private audit event>"
