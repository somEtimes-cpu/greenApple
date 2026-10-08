"""Minimal durable audit records, no backfill.

Populated downgrade destroys audit history. This is test/forward-correction
tooling, not a recommended production rollback after financial use.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261007_0006"
down_revision = "20261006_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    timestamp = (
        "CURRENT_TIMESTAMP"
        if op.get_bind().dialect.name == "sqlite"
        else "statement_timestamp()"
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid()),
        sa.Column("user_id", sa.Uuid()),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("resource_type", sa.String(64)),
        sa.Column("resource_id", sa.Uuid()),
        sa.Column("request_id", sa.String(128)),
        sa.Column(
            "metadata_json",
            sa.JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text(timestamp),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_audit_events_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_audit_events_user",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
    )
    op.create_index("ix_audit_events_ledger_id", "audit_events", ["ledger_id"])
    op.create_index("ix_audit_events_user_id", "audit_events", ["user_id"])


def downgrade() -> None:
    op.drop_table("audit_events")
