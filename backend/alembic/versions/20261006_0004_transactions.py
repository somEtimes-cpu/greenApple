"""Ledger-owned transaction facts; no posting, provisioning or backfill.

Downgrade destroys transaction history. It is test/forward-correction tooling,
not a recommended production rollback after financial records exist.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261006_0004"
down_revision = "20261005_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ux_payment_methods_ledger_id_id",
        "payment_methods",
        ["ledger_id", "id"],
        unique=True,
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", onupdate="NO ACTION", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("transaction_kind", sa.String(24), nullable=False),
        sa.Column("amount", sa.Numeric(19, 4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True)),
        sa.Column("merchant_display_name", sa.String(255)),
        sa.Column("source_name", sa.String(255)),
        sa.Column("payment_method_id", sa.Uuid()),
        sa.Column("notes", sa.Text()),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'confirmed'"),
        ),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", onupdate="NO ACTION", ondelete="NO ACTION"),
            nullable=False,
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
            "direction IN ('inflow', 'outflow')", name="ck_transactions_direction"
        ),
        sa.CheckConstraint(
            "transaction_kind IN ('purchase', 'income', 'refund', 'reimbursement', "
            "'transfer', 'adjustment')",
            name="ck_transactions_kind",
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'voided')", name="ck_transactions_status"
        ),
        sa.CheckConstraint(
            "(transaction_kind = 'purchase' AND direction = 'outflow') OR "
            "(transaction_kind IN ('income', 'refund', 'reimbursement') AND "
            "direction = 'inflow') OR transaction_kind IN ('transfer', 'adjustment')",
            name="ck_transactions_direction_kind",
        ),
        sa.CheckConstraint(
            "amount >= 0 AND amount <= 999999999999999.9999",
            name="ck_transactions_amount_bounds",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND "
            "substr(currency, 1, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z') AND "
            "substr(currency, 2, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z') AND "
            "substr(currency, 3, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L',"
            "'M','N','O','P','Q','R','S','T','U','V','W','X','Y','Z')",
            name="ck_transactions_currency_shape",
        ),
        *(
            sa.CheckConstraint(
                f"{field} IS NULL OR (length(trim({field})) > 0 "
                f"AND length({field}) <= 255)",
                name=f"ck_transactions_{field}_nonblank_length",
            )
            for field in ("merchant_display_name", "source_name")
        ),
        sa.CheckConstraint(
            "notes IS NULL OR length(trim(notes)) > 0",
            name="ck_transactions_notes_nonblank",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "payment_method_id"],
            ["payment_methods.ledger_id", "payment_methods.id"],
            name="fk_transactions_ledger_payment_method",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
            deferrable=False,
            match="SIMPLE",
        ),
    )
    op.create_index(
        "ix_transactions_ledger_occurred_on_id",
        "transactions",
        ["ledger_id", sa.text("occurred_on DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_transactions_ledger_payment_method",
        "transactions",
        ["ledger_id", "payment_method_id"],
    )


def downgrade() -> None:
    op.drop_table("transactions")
    op.drop_index("ux_payment_methods_ledger_id_id", table_name="payment_methods")
