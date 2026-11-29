from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EvidenceBundleStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PREPROCESSING = "preprocessing"
    EXTRACTING = "extracting"
    INTERPRETING = "interpreting"
    REVIEW_REQUIRED = "review_required"
    READY = "ready"
    SAVED = "saved"
    FAILED = "failed"


class EvidenceBundle(Base):
    __tablename__ = "evidence_bundles"
    __table_args__ = (
        CheckConstraint(
            "length(trim(source_type)) > 0",
            name="ck_evidence_bundles_source_type_nonblank",
        ),
        Index("ux_evidence_bundles_ledger_id_id", "ledger_id", "id", unique=True),
        Index("ix_evidence_bundles_created_by", "created_by_user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", onupdate="NO ACTION", ondelete="NO ACTION")
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", onupdate="NO ACTION", ondelete="NO ACTION")
    )
    source_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[EvidenceBundleStatus] = mapped_column(
        Enum(
            EvidenceBundleStatus,
            values_callable=lambda values: [v.value for v in values],
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=32,
            name="ck_evidence_bundles_status",
        ),
        server_default=text("'uploaded'"),
    )
    title: Mapped[str | None] = mapped_column(String(255))
    user_notes: Mapped[str | None] = mapped_column(Text)
    model_summary: Mapped[str | None] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    processing_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    processing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# Nested replace keeps the hex check identical on PostgreSQL and SQLite smoke tests.
_sha256_remainder = "sha256"
for _digit in "0123456789abcdef":
    _sha256_remainder = f"replace({_sha256_remainder}, '{_digit}', '')"


class EvidenceFile(Base):
    __tablename__ = "evidence_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_evidence_files_ledger_bundle",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
            deferrable=False,
        ),
        UniqueConstraint(
            "evidence_bundle_id", "file_order", name="uq_evidence_files_bundle_order"
        ),
        Index("ix_evidence_files_ledger_bundle", "ledger_id", "evidence_bundle_id"),
        CheckConstraint(
            "preprocessing_failure_code IN ('invalid_content', 'storage_unavailable', "
            "'database_unavailable', 'processing_busy', 'processing_failed')",
            name="ck_evidence_files_preprocessing_failure_code",
        ),
        CheckConstraint("file_order >= 0", name="ck_evidence_files_order_nonnegative"),
        CheckConstraint(
            f"length(sha256) = 64 AND length({_sha256_remainder}) = 0",
            name="ck_evidence_files_sha256",
        ),
        CheckConstraint(
            "length(trim(media_type)) > 0", name="ck_evidence_files_media_type_nonblank"
        ),
        *(
            CheckConstraint(
                f"{field} >= 0", name=f"ck_evidence_files_{field}_nonnegative"
            )
            for field in (
                "byte_size_original",
                "byte_size_archival",
                "byte_size_processing",
                "byte_size_image",
            )
        ),
        CheckConstraint(
            "(image_storage_key IS NULL) = (preview_storage_key IS NULL)",
            name="ck_evidence_files_image_with_preview",
        ),
        *(
            CheckConstraint(f"{field} > 0", name=f"ck_evidence_files_{field}_positive")
            for field in ("source_width", "source_height")
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    ledger_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ledgers.id", onupdate="NO ACTION", ondelete="NO ACTION")
    )
    evidence_bundle_id: Mapped[UUID] = mapped_column(Uuid)
    file_order: Mapped[int] = mapped_column(Integer)
    original_filename: Mapped[str | None] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(100))
    source_width: Mapped[int | None] = mapped_column(Integer)
    source_height: Mapped[int | None] = mapped_column(Integer)
    original_storage_key: Mapped[str | None] = mapped_column(String(1024))
    image_storage_key: Mapped[str | None] = mapped_column(String(1024))
    preview_storage_key: Mapped[str | None] = mapped_column(String(1024))
    # Older three-copy layout; cleared when a file is converted to image/preview.
    archival_storage_key: Mapped[str | None] = mapped_column(String(1024))
    processing_storage_key: Mapped[str | None] = mapped_column(String(1024))
    thumbnail_storage_key: Mapped[str | None] = mapped_column(String(1024))
    sha256: Mapped[str] = mapped_column(CHAR(64))
    preprocessing_failure_code: Mapped[str | None] = mapped_column(String(32))
    perceptual_hash: Mapped[str | None] = mapped_column(String(128))
    byte_size_original: Mapped[int] = mapped_column(BigInteger)
    byte_size_image: Mapped[int | None] = mapped_column(BigInteger)
    byte_size_archival: Mapped[int | None] = mapped_column(BigInteger)
    byte_size_processing: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
