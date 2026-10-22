"""Add nullable semantic token counts; no backfill or financial changes.

Retain on application rollback. Explicit downgrade loses only token telemetry.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261021_0015"
down_revision = "20261019_0014"
branch_labels = None
depends_on = None

_COLUMNS = ("prompt_tokens", "output_tokens", "thinking_tokens")


def upgrade() -> None:
    with op.batch_alter_table("transaction_proposals") as batch:
        for name in _COLUMNS:
            batch.add_column(sa.Column(name, sa.Integer(), nullable=True))
            batch.create_check_constraint(
                f"ck_transaction_proposals_{name}",
                f"{name} >= 0 AND {name} <= 2147483647",
            )


def downgrade() -> None:
    with op.batch_alter_table("transaction_proposals") as batch:
        for name in reversed(_COLUMNS):
            batch.drop_constraint(f"ck_transaction_proposals_{name}", type_="check")
            batch.drop_column(name)
