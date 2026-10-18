"""Add independent evidence metadata; no backfill or predecessor changes.

Populated downgrade destroys evidence metadata (never storage objects). Use only
on disposable databases; keep the additive tables for production code rollback.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261018_0008"
down_revision = "20261016_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_bundles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="uploaded"),
        sa.Column("title", sa.String(255)),
        sa.Column("user_notes", sa.Text()),
        sa.Column("model_summary", sa.Text()),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("processing_started_at", sa.DateTime(timezone=True)),
        sa.Column("processing_completed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "length(trim(source_type)) > 0",
            name="ck_evidence_bundles_source_type_nonblank",
        ),
        sa.CheckConstraint(
            "status IN ('uploaded', 'queued', 'preprocessing', 'extracting', "
            "'interpreting', 'review_required', 'ready', 'saved', 'failed')",
            name="ck_evidence_bundles_status",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"], ["ledgers.id"], onupdate="NO ACTION", ondelete="NO ACTION"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )
    op.create_index(
        "ux_evidence_bundles_ledger_id_id",
        "evidence_bundles",
        ["ledger_id", "id"],
        unique=True,
    )
    op.create_index(
        "ix_evidence_bundles_created_by", "evidence_bundles", ["created_by_user_id"]
    )
    remainder = "sha256"
    for digit in "0123456789abcdef":
        remainder = f"replace({remainder}, '{digit}', '')"
    op.create_table(
        "evidence_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_bundle_id", sa.Uuid(), nullable=False),
        sa.Column("file_order", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(255)),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("source_width", sa.Integer()),
        sa.Column("source_height", sa.Integer()),
        sa.Column("original_storage_key", sa.String(1024)),
        sa.Column("archival_storage_key", sa.String(1024)),
        sa.Column("processing_storage_key", sa.String(1024)),
        sa.Column("thumbnail_storage_key", sa.String(1024)),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("perceptual_hash", sa.String(128)),
        sa.Column("byte_size_original", sa.BigInteger(), nullable=False),
        sa.Column("byte_size_archival", sa.BigInteger()),
        sa.Column("byte_size_processing", sa.BigInteger()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"], ["ledgers.id"], onupdate="NO ACTION", ondelete="NO ACTION"
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_evidence_files_ledger_bundle",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
            deferrable=False,
        ),
        sa.UniqueConstraint(
            "evidence_bundle_id", "file_order", name="uq_evidence_files_bundle_order"
        ),
        sa.CheckConstraint(
            "file_order >= 0", name="ck_evidence_files_order_nonnegative"
        ),
        sa.CheckConstraint(
            f"length(sha256) = 64 AND length({remainder}) = 0",
            name="ck_evidence_files_sha256",
        ),
        sa.CheckConstraint(
            "length(trim(media_type)) > 0", name="ck_evidence_files_media_type_nonblank"
        ),
        *(
            sa.CheckConstraint(
                f"{field} >= 0", name=f"ck_evidence_files_{field}_nonnegative"
            )
            for field in (
                "byte_size_original",
                "byte_size_archival",
                "byte_size_processing",
            )
        ),
        *(
            sa.CheckConstraint(
                f"{field} > 0", name=f"ck_evidence_files_{field}_positive"
            )
            for field in ("source_width", "source_height")
        ),
    )
    op.create_index(
        "ix_evidence_files_ledger_bundle",
        "evidence_files",
        ["ledger_id", "evidence_bundle_id"],
    )


def downgrade() -> None:
    op.drop_table("evidence_files")
    op.drop_table("evidence_bundles")
