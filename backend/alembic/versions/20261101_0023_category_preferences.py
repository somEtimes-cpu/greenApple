"""Expand item concepts and ledger category preferences without rewriting history."""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0023"
down_revision = "20261101_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transaction_items") as batch:
        batch.add_column(sa.Column("concept_key", sa.String(64), nullable=True))
        batch.create_check_constraint(
            "ck_transaction_items_concept",
            "concept_key IS NULL OR length(concept_key) BETWEEN 1 AND 64",
        )
    op.create_index(
        "ix_transaction_items_concept_confirmation",
        "transaction_items",
        ["ledger_id", "concept_key", "updated_at", "id"],
        postgresql_where=sa.text("user_confirmed"),
    )
    op.create_table(
        "user_category_preferences",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), sa.ForeignKey("ledgers.id"), nullable=False),
        sa.Column("concept_key", sa.String(255), nullable=False),
        sa.Column("preferred_category_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "observation_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True
        ),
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
            ["ledger_id", "preferred_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_category_preferences_ledger_category",
        ),
        sa.UniqueConstraint(
            "ledger_id", "concept_key", name="uq_category_preferences_concept"
        ),
        sa.CheckConstraint(
            "source IN ('user', 'learned')", name="ck_category_preferences_source"
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_category_preferences_confidence",
        ),
        sa.CheckConstraint(
            "observation_count >= 0", name="ck_category_preferences_count"
        ),
        sa.CheckConstraint(
            "length(concept_key) BETWEEN 1 AND 64",
            name="ck_category_preferences_concept",
        ),
        sa.CheckConstraint(
            "source <> 'user' OR (confidence = 1 AND created_by_user_id IS NOT NULL)",
            name="ck_category_preferences_user",
        ),
    )
    op.create_index(
        "ix_category_preferences_ledger_category",
        "user_category_preferences",
        ["ledger_id", "preferred_category_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT 1 FROM user_category_preferences LIMIT 1")
    ) or connection.scalar(
        sa.text("SELECT 1 FROM transaction_items WHERE concept_key IS NOT NULL LIMIT 1")
    ):
        raise RuntimeError("Retain schema: category preference data prevents downgrade")
    op.drop_table("user_category_preferences")
    op.drop_index(
        "ix_transaction_items_concept_confirmation", table_name="transaction_items"
    )
    with op.batch_alter_table("transaction_items") as batch:
        batch.drop_constraint("ck_transaction_items_concept", type_="check")
        batch.drop_column("concept_key")
