"""Add correction history without changing existing financial rows."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261031_0017"
down_revision = "20261022_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "correction_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column(
            "previous_value",
            sa.JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
        sa.Column(
            "corrected_value",
            sa.JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "context_json",
            sa.JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "entity_type IN ('transaction')", name="ck_correction_events_entity_type"
        ),
    )
    op.create_index(
        "ix_correction_events_ledger_entity",
        "correction_events",
        ["ledger_id", "entity_type", "entity_id"],
    )


def downgrade() -> None:
    op.drop_table("correction_events")
