"""Add nullable per-file preprocessing failure code; no backfill."""

import sqlalchemy as sa

from alembic import op

revision = "20261018_0010"
down_revision = "20261018_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("evidence_files") as batch:
        batch.add_column(
            sa.Column("preprocessing_failure_code", sa.String(32), nullable=True)
        )
        batch.create_check_constraint(
            "ck_evidence_files_preprocessing_failure_code",
            "preprocessing_failure_code IN ('invalid_content', 'storage_unavailable', "
            "'database_unavailable', 'processing_busy', 'processing_failed')",
        )


def downgrade() -> None:
    with op.batch_alter_table("evidence_files") as batch:
        batch.drop_constraint(
            "ck_evidence_files_preprocessing_failure_code", type_="check"
        )
        batch.drop_column("preprocessing_failure_code")
