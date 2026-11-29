"""Let the evidence cleanup queue hold objects of one deleted bundle."""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0027"
down_revision = "20261101_0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable and unbackfilled: existing rows are whole-ledger deletions.
    op.add_column(
        "evidence_deletions", sa.Column("evidence_bundle_id", sa.Uuid(), nullable=True)
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM evidence_deletions WHERE evidence_bundle_id IS NOT NULL "
            "LIMIT 1"
        )
    ):
        raise RuntimeError("Retain pending receipt cleanup before downgrade")
    op.drop_column("evidence_deletions", "evidence_bundle_id")
