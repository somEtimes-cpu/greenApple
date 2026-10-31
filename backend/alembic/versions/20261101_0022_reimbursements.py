"""Add reimbursement groups and memberships without rewriting transactions.

Keep schema on application rollback and disable member transaction writes.
Explicit downgrade destroys claims; use only for disposable databases or a
separately authorized removal after a backup.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0022"
down_revision = "20261101_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reimbursement_groups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ledger_id",
            sa.Uuid(),
            sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("group_type", sa.String(64), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "status", sa.String(32), nullable=False, server_default=sa.text("'open'")
        ),
        sa.Column("submitted_amount", sa.Numeric(19, 4), nullable=True),
        sa.Column("approved_amount", sa.Numeric(19, 4), nullable=True),
        sa.Column(
            "reimbursed_amount",
            sa.Numeric(19, 4),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="NO ACTION"),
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
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'submitted', 'partially_reimbursed', "
            "'reimbursed', 'closed', 'cancelled')",
            name="ck_reimbursement_groups_status",
        ),
        *(
            sa.CheckConstraint(
                f"{field} >= 0 AND {field} <= 999999999999999.9999",
                name=f"ck_reimbursement_groups_{field}",
            )
            for field in ("submitted_amount", "approved_amount", "reimbursed_amount")
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND "
            + " AND ".join(
                f"substr(currency, {position}, 1) IN "
                "('A','B','C','D','E','F','G','H','I','J','K','L','M','N',"
                "'O','P','Q','R','S','T','U','V','W','X','Y','Z')"
                for position in (1, 2, 3)
            ),
            name="ck_reimbursement_groups_currency_shape",
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0 AND length(name) <= 255",
            name="ck_reimbursement_groups_name",
        ),
    )
    op.create_index(
        "ux_reimbursement_groups_ledger_id_id",
        "reimbursement_groups",
        ["ledger_id", "id"],
        unique=True,
    )
    op.create_index(
        "ix_reimbursement_groups_ledger_status_id",
        "reimbursement_groups",
        ["ledger_id", "status", "id"],
    )
    op.create_index(
        "ix_reimbursement_groups_creator",
        "reimbursement_groups",
        ["created_by_user_id"],
    )
    for membership, amount, comparison in (
        ("expenses", "reimbursable_amount", ">="),
        ("payments", "applied_amount", ">"),
    ):
        table = f"reimbursement_{membership}"
        expense_columns = (
            [
                sa.Column(
                    "claim_status",
                    sa.String(32),
                    nullable=False,
                    server_default=sa.text("'planned'"),
                ),
                sa.CheckConstraint(
                    "claim_status IN ('planned', 'submitted', 'approved', "
                    "'partially_approved', 'rejected', 'personal', 'unresolved')",
                    name="ck_reimbursement_expenses_claim_status",
                ),
            ]
            if membership == "expenses"
            else []
        )
        op.create_table(
            table,
            sa.Column("reimbursement_group_id", sa.Uuid(), primary_key=True),
            sa.Column("transaction_id", sa.Uuid(), primary_key=True),
            sa.Column(
                "ledger_id",
                sa.Uuid(),
                sa.ForeignKey("ledgers.id", ondelete="NO ACTION"),
                nullable=False,
            ),
            sa.Column(amount, sa.Numeric(19, 4), nullable=False),
            *expense_columns,
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.ForeignKeyConstraint(
                ["ledger_id", "reimbursement_group_id"],
                ["reimbursement_groups.ledger_id", "reimbursement_groups.id"],
                name=f"fk_{table}_ledger_group",
                ondelete="NO ACTION",
            ),
            sa.ForeignKeyConstraint(
                ["ledger_id", "transaction_id"],
                ["transactions.ledger_id", "transactions.id"],
                name=f"fk_{table}_ledger_transaction",
                ondelete="NO ACTION",
            ),
            sa.CheckConstraint(
                f"{amount} {comparison} 0 AND {amount} <= 999999999999999.9999",
                name=f"ck_{table}_amount",
            ),
        )
        op.create_index(
            f"ix_{table}_group",
            table,
            ["ledger_id", "reimbursement_group_id", "transaction_id"],
        )
        op.create_index(
            f"ix_{table}_transaction",
            table,
            ["ledger_id", "transaction_id", "reimbursement_group_id"],
        )


def downgrade() -> None:
    op.drop_table("reimbursement_payments")
    op.drop_table("reimbursement_expenses")
    op.drop_table("reimbursement_groups")
