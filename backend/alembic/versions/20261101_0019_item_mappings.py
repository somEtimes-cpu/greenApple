"""Explicit item mapping memory; preserve financial rows and correction history."""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0019"
down_revision = "20261031_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    constraints = (
        [
            sa.CheckConstraint(
                "descriptor_digest = encode(sha256(convert_to("
                "normalized_descriptor_key, 'UTF8')), 'hex')",
                name="ck_item_mappings_digest",
            )
        ]
        if op.get_bind().dialect.name == "postgresql"
        else []
    )
    op.create_table(
        "merchant_item_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("merchant_id", sa.Uuid(), nullable=False),
        sa.Column("normalized_descriptor_key", sa.Text(), nullable=False),
        sa.Column("descriptor_digest", sa.String(64), nullable=False),
        sa.Column("raw_descriptor_example", sa.Text(), nullable=True),
        sa.Column("preferred_category_id", sa.Uuid(), nullable=True),
        sa.Column(
            "observation_count", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("correction_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "agreeing_observation_count",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "merchant_id"],
            ["merchants.ledger_id", "merchants.id"],
            name="fk_item_mappings_ledger_merchant",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "preferred_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_item_mappings_ledger_category",
            ondelete="NO ACTION",
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "merchant_id",
            "descriptor_digest",
            name="uq_item_mappings_ledger_merchant_descriptor",
        ),
        sa.CheckConstraint(
            "observation_count >= 1 AND correction_count >= 0 "
            "AND correction_count < observation_count "
            "AND agreeing_observation_count >= 1 "
            "AND agreeing_observation_count <= observation_count - correction_count",
            name="ck_item_mappings_counts",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_item_mappings_confidence"
        ),
        sa.CheckConstraint(
            "length(normalized_descriptor_key) > 0", name="ck_item_mappings_key"
        ),
        *constraints,
    )
    op.create_index(
        "ix_item_mappings_ledger_category",
        "merchant_item_mappings",
        ["ledger_id", "preferred_category_id"],
    )
    with op.batch_alter_table("correction_events") as batch:
        batch.drop_constraint("ck_correction_events_entity_type", type_="check")
        batch.create_check_constraint(
            "ck_correction_events_entity_type",
            "entity_type IN ('transaction', 'transaction_item')",
        )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM correction_events "
            "WHERE entity_type = 'transaction_item' LIMIT 1"
        )
    ):
        raise RuntimeError("Retain schema: item correction history prevents downgrade")
    with op.batch_alter_table("correction_events") as batch:
        batch.drop_constraint("ck_correction_events_entity_type", type_="check")
        batch.create_check_constraint(
            "ck_correction_events_entity_type", "entity_type IN ('transaction')"
        )
    op.drop_table("merchant_item_mappings")
