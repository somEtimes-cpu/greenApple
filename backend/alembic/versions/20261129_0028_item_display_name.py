"""Store a readable item name beside the receipt's own line text."""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0028"
down_revision = "20261129_0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable, no backfill: existing items keep showing their receipt text.
    op.add_column(
        "transaction_items", sa.Column("display_name", sa.String(120), nullable=True)
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM transaction_items WHERE display_name IS NOT NULL LIMIT 1"
        )
    ):
        raise RuntimeError("Retain readable item names before downgrade")
    op.drop_column("transaction_items", "display_name")
