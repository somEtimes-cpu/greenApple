"""Explicitly created ledger payment metadata; no initialization or backfill.

Downgrade destroys payment metadata. This is test/forward-correction tooling,
not a recommended production rollback after payment data exists.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261005_0003"
down_revision = "20260930_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_methods",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), sa.ForeignKey("ledgers.id"), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("network", sa.String(32)),
        sa.Column("nickname", sa.String(100)),
        sa.Column("last_four", sa.CHAR(4)),
        sa.Column("institution", sa.String(120)),
        sa.Column(
            "active", sa.Boolean(), nullable=False, server_default=sa.text("true")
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
        sa.CheckConstraint("type IN ('cash', 'card')", name="ck_payment_methods_type"),
        sa.CheckConstraint(
            "(type = 'cash' AND last_four IS NULL AND network IS NULL "
            "AND institution IS NULL) OR "
            "(type = 'card' AND last_four IS NOT NULL AND length(last_four) = 4 AND "
            "replace(replace(replace(replace(replace(replace(replace(replace(replace(replace("
            "last_four, '0', ''), '1', ''), '2', ''), '3', ''), '4', ''), "
            "'5', ''), '6', ''), '7', ''), '8', ''), '9', '') = '')",
            name="ck_payment_methods_type_metadata",
        ),
        *(
            sa.CheckConstraint(
                f"{field} IS NULL OR (length(trim({field})) > 0 "
                f"AND length({field}) <= {limit})",
                name=f"ck_payment_methods_{field}_nonblank_length",
            )
            for field, limit in (
                ("network", 32),
                ("nickname", 100),
                ("institution", 120),
            )
        ),
    )
    op.create_index("ix_payment_methods_ledger_id", "payment_methods", ["ledger_id"])
    op.create_index(
        "ux_payment_methods_ledger_cash",
        "payment_methods",
        ["ledger_id"],
        unique=True,
        postgresql_where=sa.text("type = 'cash'"),
        sqlite_where=sa.text("type = 'cash'"),
    )


def downgrade() -> None:
    op.drop_index("ux_payment_methods_ledger_cash", table_name="payment_methods")
    op.drop_index("ix_payment_methods_ledger_id", table_name="payment_methods")
    op.drop_table("payment_methods")
