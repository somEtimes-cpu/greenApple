"""Add isolated shadow observations; no modification of existing rows."""

import sqlalchemy as sa

from alembic import op

revision = "20261022_0016"
down_revision = "20261021_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "decision_shadow_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), sa.ForeignKey("ledgers.id"), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.String(150), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("choice_category_id", sa.Uuid(), nullable=True),
        sa.Column("probability", sa.Numeric(19, 18), nullable=True),
        sa.Column("confidence", sa.Numeric(19, 18), nullable=True),
        sa.Column("options_count", sa.Integer(), nullable=False),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("cost", sa.Numeric(24, 18), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("proposal_id", name="uq_decision_shadow_proposal"),
        sa.ForeignKeyConstraint(
            ["ledger_id", "proposal_id"],
            ["transaction_proposals.ledger_id", "transaction_proposals.id"],
            name="fk_decision_shadow_ledger_proposal",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "choice_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_decision_shadow_ledger_category",
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'skipped', 'failed')", name="ck_decision_shadow_status"
        ),
        sa.CheckConstraint(
            "options_count BETWEEN 0 AND 50", name="ck_decision_shadow_options"
        ),
        sa.CheckConstraint("latency_ms >= 0", name="ck_decision_shadow_latency"),
        sa.CheckConstraint(
            "input_tokens BETWEEN 0 AND 2147483647", name="ck_decision_shadow_tokens"
        ),
        sa.CheckConstraint(
            "cost >= 0 AND cost < 1000000", name="ck_decision_shadow_cost"
        ),
        sa.CheckConstraint(
            "probability BETWEEN 0 AND 1", name="ck_decision_shadow_probability"
        ),
        sa.CheckConstraint(
            "confidence BETWEEN 0 AND 1", name="ck_decision_shadow_confidence"
        ),
        sa.CheckConstraint(
            "(status = 'ok' AND choice_category_id IS NOT NULL "
            "AND probability IS NOT NULL "
            "AND confidence IS NOT NULL AND input_tokens IS NOT NULL "
            "AND cost IS NOT NULL "
            "AND options_count >= 2) OR (status <> 'ok' AND choice_category_id IS NULL "
            "AND probability IS NULL AND confidence IS NULL)",
            name="ck_decision_shadow_result",
        ),
    )
    op.create_index(
        "ix_decision_shadow_ledger_id", "decision_shadow_results", ["ledger_id", "id"]
    )


def downgrade() -> None:
    op.drop_table("decision_shadow_results")
