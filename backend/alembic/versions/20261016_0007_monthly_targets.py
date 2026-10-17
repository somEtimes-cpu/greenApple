"""Optional monthly references; no seed or predecessor changes.

Downgrade destroys targets only. Use it for disposable tests/forward correction,
not as recommended production rollback after references have been saved.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0007"
down_revision = "20261007_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    timestamp = (
        "CURRENT_TIMESTAMP"
        if op.get_bind().dialect.name == "sqlite"
        else "statement_timestamp()"
    )
    op.create_table(
        "monthly_targets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("target_amount", sa.Numeric(19, 4), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text(timestamp),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text(timestamp),
        ),
        sa.CheckConstraint(
            "target_amount >= 0 AND target_amount <= 999999999999999.9999",
            name="ck_monthly_targets_amount_bounds",
        ),
        sa.CheckConstraint(
            "month >= '0001-01-01' AND month <= '9999-12-01'",
            name="ck_monthly_targets_month_bounds",
        ),
        sa.CheckConstraint(
            sa.extract("day", sa.column("month")) == 1,
            name="ck_monthly_targets_month_first_day",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND "
            "substr(currency, 1, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z') AND "
            "substr(currency, 2, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z') AND "
            "substr(currency, 3, 1) IN ('A','B','C','D','E','F','G',"
            "'H','I','J','K','L','M','N','O','P','Q','R','S','T','U','V','W',"
            "'X','Y','Z')",
            name="ck_monthly_targets_currency_shape",
        ),
        sa.CheckConstraint(
            "notes IS NULL OR (length(trim(notes)) > 0 AND length(notes) <= 500)",
            name="ck_monthly_targets_notes_nonblank_length",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id"],
            ["ledgers.id"],
            name="fk_monthly_targets_ledger",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
            deferrable=False,
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "month",
            "currency",
            name="uq_monthly_targets_ledger_month_currency",
        ),
    )


def downgrade() -> None:
    op.drop_table("monthly_targets")
