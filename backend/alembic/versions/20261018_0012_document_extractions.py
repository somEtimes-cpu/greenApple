"""Persist objective extraction per run; additive, with no backfill.

Application rollback retains this table. Explicit downgrade discards extraction
history; use only on disposable databases or with separate authorization.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261018_0012"
down_revision = "20261018_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_extractions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_bundle_id", sa.Uuid(), nullable=False),
        sa.Column("processing_run_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("model_name", sa.String(150), nullable=False),
        sa.Column("model_version", sa.String(150), nullable=True),
        sa.Column("extraction_version", sa.String(64), nullable=False),
        sa.Column(
            "raw_output", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False
        ),
        sa.Column(
            "normalized_output",
            sa.JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_document_extractions_ledger_bundle",
            ondelete="NO ACTION",
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "evidence_bundle_id",
            "processing_run_id",
            name="uq_document_extractions_run",
        ),
        *(
            sa.CheckConstraint(
                f"length(trim({field})) > 0",
                name=f"ck_document_extractions_{field}_nonblank",
            )
            for field in ("provider", "model_name", "extraction_version")
        ),
        *(
            sa.CheckConstraint(
                f"jsonb_typeof({field}) = 'object'",
                name=f"ck_document_extractions_{field}_object",
            ).ddl_if(dialect="postgresql")
            for field in ("raw_output", "normalized_output")
        ),
    )
    op.create_index(
        "ix_document_extractions_latest",
        "document_extractions",
        ["ledger_id", "evidence_bundle_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("document_extractions")
