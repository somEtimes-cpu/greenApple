"""Add optional dismissal memory and explicit claim submission time."""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0024"
down_revision = "20261101_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reimbursement_groups",
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "suggestion_dismissals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), sa.ForeignKey("ledgers.id"), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_transaction_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_group_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_suggestion_dismissals_source",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "candidate_transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_suggestion_dismissals_transaction",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "candidate_group_id"],
            ["reimbursement_groups.ledger_id", "reimbursement_groups.id"],
            name="fk_suggestion_dismissals_group",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "(kind IN ('refund', 'forgotten_expense') AND "
            "candidate_transaction_id IS NOT NULL AND candidate_group_id IS NULL "
            "AND candidate_id = candidate_transaction_id "
            "AND candidate_id <> transaction_id) OR "
            "(kind = 'reimbursement_group' AND candidate_group_id IS NOT NULL "
            "AND candidate_transaction_id IS NULL "
            "AND candidate_id = candidate_group_id)",
            name="ck_suggestion_dismissals_target",
        ),
        sa.UniqueConstraint(
            "ledger_id",
            "transaction_id",
            "kind",
            "candidate_id",
            name="uq_suggestion_dismissals_candidate",
        ),
    )
    op.create_index(
        "ix_suggestion_dismissals_transaction",
        "suggestion_dismissals",
        ["ledger_id", "candidate_transaction_id"],
    )
    op.create_index(
        "ix_suggestion_dismissals_group",
        "suggestion_dismissals",
        ["ledger_id", "candidate_group_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT 1 FROM suggestion_dismissals LIMIT 1")
    ) or connection.scalar(
        sa.text(
            "SELECT 1 FROM reimbursement_groups WHERE submitted_at IS NOT NULL LIMIT 1"
        )
    ):
        raise RuntimeError(
            "Retain schema: suggestion/submission data prevents downgrade"
        )
    op.drop_table("suggestion_dismissals")
    with op.batch_alter_table("reimbursement_groups") as batch:
        batch.drop_column("submitted_at")
