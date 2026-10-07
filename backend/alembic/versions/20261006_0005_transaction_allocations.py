"""Canonical allocations, without backfill or aggregate triggers.

Populated downgrade destroys classification/provenance: test/forward-correction
tooling only, not a safe production rollback after financial use.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261006_0005"
down_revision = "20261006_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ux_transactions_ledger_id_id", "transactions", ["ledger_id", "id"], unique=True
    )
    op.create_index(
        "ux_categories_ledger_id_id", "categories", ["ledger_id", "id"], unique=True
    )
    op.create_table(
        "transaction_allocations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(19, 4), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4)),
        sa.Column(
            "user_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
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
        sa.CheckConstraint(
            "amount > 0 AND amount <= 999999999999999.9999",
            name="ck_transaction_allocations_amount_bounds",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_transaction_allocations_confidence_bounds",
        ),
        sa.CheckConstraint(
            "source IN ('user', 'model', 'learned_rule', 'item_rollup', "
            "'default_unclassified')",
            name="ck_transaction_allocations_source",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_transaction_allocations_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_allocations_ledger_transaction",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_transaction_allocations_ledger_category",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
    )
    op.create_index(
        "ux_transaction_allocations_ledger_transaction_category",
        "transaction_allocations",
        ["ledger_id", "transaction_id", "category_id"],
        unique=True,
    )
    op.create_index(
        "ix_transaction_allocations_ledger_category",
        "transaction_allocations",
        ["ledger_id", "category_id"],
    )


def downgrade() -> None:
    op.drop_table("transaction_allocations")
    op.drop_index("ux_categories_ledger_id_id", table_name="categories")
    op.drop_index("ux_transactions_ledger_id_id", table_name="transactions")
