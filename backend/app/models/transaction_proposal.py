"""Private suggestions; never authoritative transactions."""

from datetime import datetime
from decimal import Decimal
from typing import Any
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


class TransactionProposal(Base):
    __tablename__ = "transaction_proposals"
    __table_args__ = (
        UniqueConstraint(
            "ledger_id", "id", name="uq_transaction_proposals_ledger_id_id"
        ),
        ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_transaction_proposals_ledger_bundle",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "document_extraction_id"],
            ["document_extractions.ledger_id", "document_extractions.id"],
            name="fk_transaction_proposals_ledger_extraction",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'superseded')",
            name="ck_transaction_proposals_status",
        ),
        CheckConstraint(
            "origin IN ('evidence', 'natural_language', 'manual_assist')",
            name="ck_transaction_proposals_origin",
        ),
        CheckConstraint(
            "overall_confidence >= 0 AND overall_confidence <= 1",
            name="ck_transaction_proposals_confidence",
        ),
        *(
            CheckConstraint(
                f"{field} >= 0 AND {field} <= 2147483647",
                name=f"ck_transaction_proposals_{field}",
            )
            for field in ("prompt_tokens", "output_tokens", "thinking_tokens")
        ),
        CheckConstraint(
            "(status = 'accepted') = (accepted_at IS NOT NULL)",
            name="ck_transaction_proposals_accepted_at",
        ),
        CheckConstraint(
            "(status = 'rejected') = (rejected_at IS NOT NULL)",
            name="ck_transaction_proposals_rejected_at",
        ),
        CheckConstraint(
            "jsonb_typeof(normalized_candidate) = 'object'",
            name="ck_transaction_proposals_candidate_object",
        ).ddl_if(dialect="postgresql"),
        *(
            CheckConstraint(
                f"octet_length({field}::text) <= 4194304",
                name=f"ck_transaction_proposals_{field}_size",
            ).ddl_if(dialect="postgresql")
            for field in ("raw_model_output", "normalized_candidate")
        ),
        Index(
            "uq_transaction_proposals_pending_bundle",
            "evidence_bundle_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_transaction_proposals_ledger_id_id", "ledger_id", "id"),
        Index(
            "ix_transaction_proposals_ledger_extraction",
            "ledger_id",
            "document_extraction_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", ondelete="NO ACTION")
    )
    evidence_bundle_id: Mapped[UUID | None] = mapped_column(Uuid)
    document_extraction_id: Mapped[UUID | None] = mapped_column(Uuid)
    origin: Mapped[str] = mapped_column(String(32))
    raw_user_input: Mapped[str | None] = mapped_column(Text)
    semantic_provider: Mapped[str | None] = mapped_column(String(100))
    semantic_model: Mapped[str | None] = mapped_column(String(150))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    thinking_tokens: Mapped[int | None] = mapped_column(Integer)
    raw_model_output: Mapped[Any | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    )
    normalized_candidate: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    requires_review: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return "<private transaction proposal>"
