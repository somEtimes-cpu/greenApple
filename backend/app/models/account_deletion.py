"""Minimal deletion audit and private durable object cleanup, outside any ledger."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DeletionTombstone(Base):
    __tablename__ = "deletion_tombstones"
    __table_args__ = (
        CheckConstraint(
            "(ledger_hash IS NULL) <> (subject_hash IS NULL)",
            name="ck_deletion_tombstones_subject",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    subject_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    counts: Mapped[dict[str, int]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EvidenceDeletion(Base):
    __tablename__ = "evidence_deletions"
    __table_args__ = (
        Index("ix_evidence_deletions_retry", "attempts", "created_at", "key"),
    )

    # No FK: this cleanup obligation must survive the ledger's deletion.
    key: Mapped[str] = mapped_column(String(1024), primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    # Set when one bundle was deleted from a live ledger; purge waits for it to go.
    evidence_bundle_id: Mapped[UUID | None] = mapped_column(Uuid)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
