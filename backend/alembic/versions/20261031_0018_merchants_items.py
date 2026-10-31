"""Add private merchant identity and optional accepted items; no data backfill.

Retain schema on application rollback. Explicit downgrade loses enrichment;
only run on disposable databases or with separate real-data authorization.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261031_0018"
down_revision = "20261031_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "merchants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("canonical_name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "ledger_id", "normalized_name", name="uq_merchants_ledger_name"
        ),
        sa.UniqueConstraint("ledger_id", "id", name="uq_merchants_ledger_id_id"),
    )
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("merchant_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_transactions_ledger_merchant",
            "merchants",
            ["ledger_id", "merchant_id"],
            ["ledger_id", "id"],
            ondelete="NO ACTION",
        )
    op.create_index(
        "ix_transactions_ledger_merchant", "transactions", ["ledger_id", "merchant_id"]
    )
    op.create_table(
        "transaction_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("item_order", sa.Integer(), nullable=False),
        sa.Column("raw_description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(19, 4), nullable=True),
        sa.Column("unit_price", sa.Numeric(19, 4), nullable=True),
        sa.Column("total_amount", sa.Numeric(19, 4), nullable=True),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column(
            "user_confirmed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_items_ledger_transaction",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_transaction_items_ledger_category",
            ondelete="NO ACTION",
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "transaction_id",
            "item_order",
            name="uq_transaction_items_ledger_transaction_order",
        ),
        sa.CheckConstraint("item_order >= 0", name="ck_transaction_items_order"),
        *(
            sa.CheckConstraint(
                f"{field} >= 0 AND {field} <= 999999999999999.9999",
                name=f"ck_transaction_items_{field}",
            )
            for field in ("quantity", "unit_price", "total_amount")
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_transaction_items_confidence",
        ),
    )
    op.create_index(
        "ix_transaction_items_ledger_category",
        "transaction_items",
        ["ledger_id", "category_id"],
    )
    op.create_table(
        "transaction_item_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "transaction_item_id",
            sa.Uuid(),
            sa.ForeignKey("transaction_items.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column(
            "evidence_file_id",
            sa.Uuid(),
            sa.ForeignKey("evidence_files.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("page_index", sa.Integer(), nullable=True),
        sa.Column(
            "bounding_box",
            sa.JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("extraction_confidence", sa.Numeric(5, 4), nullable=True),
        sa.CheckConstraint("page_index >= 0", name="ck_transaction_item_sources_page"),
        sa.CheckConstraint(
            "extraction_confidence >= 0 AND extraction_confidence <= 1",
            name="ck_transaction_item_sources_confidence",
        ),
    )
    for column in ("transaction_item_id", "evidence_file_id"):
        op.create_index(
            f"ix_transaction_item_sources_{column}",
            "transaction_item_sources",
            [column],
        )


def downgrade() -> None:
    op.drop_table("transaction_item_sources")
    op.drop_table("transaction_items")
    op.drop_index("ix_transactions_ledger_merchant", table_name="transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_constraint("fk_transactions_ledger_merchant", type_="foreignkey")
        batch.drop_column("merchant_id")
    op.drop_table("merchants")
