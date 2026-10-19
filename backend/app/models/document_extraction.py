from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentExtractionRecord(Base):
    __tablename__ = "document_extractions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_document_extractions_ledger_bundle",
            ondelete="NO ACTION",
        ),
        UniqueConstraint(
            "ledger_id",
            "evidence_bundle_id",
            "processing_run_id",
            name="uq_document_extractions_run",
        ),
        UniqueConstraint(
            "ledger_id", "id", name="uq_document_extractions_ledger_id_id"
        ),
        Index(
            "ix_document_extractions_latest",
            "ledger_id",
            "evidence_bundle_id",
            "created_at",
            "id",
        ),
        *(
            CheckConstraint(
                f"length(trim({field})) > 0",
                name=f"ck_document_extractions_{field}_nonblank",
            )
            for field in ("provider", "model_name", "extraction_version")
        ),
        *(
            CheckConstraint(
                f"jsonb_typeof({field}) = 'object'",
                name=f"ck_document_extractions_{field}_object",
            ).ddl_if(dialect="postgresql")
            for field in ("raw_output", "normalized_output")
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    evidence_bundle_id: Mapped[UUID] = mapped_column(Uuid)
    processing_run_id: Mapped[UUID] = mapped_column(Uuid)
    provider: Mapped[str] = mapped_column(String(100))
    model_name: Mapped[str] = mapped_column(String(150))
    model_version: Mapped[str | None] = mapped_column(String(150))
    extraction_version: Mapped[str] = mapped_column(String(64))
    raw_output: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    normalized_output: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return "<private document extraction>"
