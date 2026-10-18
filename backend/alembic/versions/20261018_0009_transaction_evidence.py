"""Add same-ledger transaction evidence links; no backfill.

Application rollback retains this additive table. Populated downgrade loses only
attachment metadata; use on disposable databases or with explicit authorization.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261018_0009"
down_revision = "20261018_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # clock_timestamp assigns attach time after acquiring the transaction lock.
    timestamp = sa.text(
        "clock_timestamp()"
        if op.get_bind().dialect.name == "postgresql"
        else "CURRENT_TIMESTAMP"
    )
    op.create_table(
        "transaction_evidence",
        sa.Column("transaction_id", sa.Uuid(), primary_key=True),
        sa.Column("evidence_bundle_id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column(
            "relation_type", sa.String(32), nullable=False, server_default="supports"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=timestamp,
        ),
        sa.CheckConstraint(
            "relation_type IN ('supports')",
            name="ck_transaction_evidence_relation_type",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_evidence_ledger_transaction",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_transaction_evidence_ledger_bundle",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_transaction_evidence_bundle",
        "transaction_evidence",
        ["evidence_bundle_id", "transaction_id"],
    )
    op.create_index(
        "ix_transaction_evidence_attach_order",
        "transaction_evidence",
        ["ledger_id", "transaction_id", "created_at", "evidence_bundle_id"],
    )


def downgrade() -> None:
    op.drop_table("transaction_evidence")
