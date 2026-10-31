"""Add transaction relations without rewriting transactions.

Keep schema on app rollback. Explicit downgrade destroys links and is only for
disposable databases or separately authorized removal after a backup.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0020"
down_revision = "20261101_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transaction_relations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("from_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("to_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("relation_type", sa.String(32), nullable=False),
        sa.Column("amount", sa.Numeric(19, 4), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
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
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        *(
            sa.ForeignKeyConstraint(
                ["ledger_id", f"{side}_transaction_id"],
                ["transactions.ledger_id", "transactions.id"],
                name=f"fk_transaction_relations_ledger_{side}",
                ondelete="NO ACTION",
            )
            for side in ("from", "to")
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "from_transaction_id",
            "to_transaction_id",
            "relation_type",
            name="uq_transaction_relations_key",
        ),
        sa.CheckConstraint(
            "from_transaction_id <> to_transaction_id",
            name="ck_transaction_relations_distinct",
        ),
        sa.CheckConstraint(
            "relation_type IN ('refund_of', 'reversal_of', "
            "'duplicate_of', 'related_to')",
            name="ck_transaction_relations_type",
        ),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 999999999999999.9999",
            name="ck_transaction_relations_amount",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_transaction_relations_confidence",
        ),
    )
    for side in ("from", "to"):
        op.create_index(
            f"ix_transaction_relations_{side}",
            "transaction_relations",
            ["ledger_id", f"{side}_transaction_id", "id"],
        )


def downgrade() -> None:
    op.drop_table("transaction_relations")
