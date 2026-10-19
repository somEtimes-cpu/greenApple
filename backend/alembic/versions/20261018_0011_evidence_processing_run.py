"""Fence evidence jobs and delayed status writes by processing run; no backfill."""

import sqlalchemy as sa

from alembic import op

revision = "20261018_0011"
down_revision = "20261018_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_bundles", sa.Column("processing_run_id", sa.Uuid(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("evidence_bundles", "processing_run_id")
