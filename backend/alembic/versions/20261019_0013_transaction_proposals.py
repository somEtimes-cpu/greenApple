"""Pending semantic proposals, separate from transactions; no backfill.

Retain this table on application rollback. Explicit downgrade discards proposal
history; use only on disposable databases or with separate authorization.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261019_0013"
down_revision = "20261018_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("document_extractions") as batch:
        batch.create_unique_constraint(
            "uq_document_extractions_ledger_id_id", ["ledger_id", "id"]
        )
    op.create_table(
        "transaction_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_bundle_id", sa.Uuid(), nullable=True),
        sa.Column("document_extraction_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("raw_user_input", sa.Text(), nullable=True),
        sa.Column("semantic_provider", sa.String(100), nullable=True),
        sa.Column("semantic_model", sa.String(150), nullable=True),
        sa.Column("prompt_version", sa.String(64), nullable=True),
        sa.Column(
            "raw_model_output",
            sa.JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
        sa.Column(
            "normalized_candidate",
            sa.JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("overall_confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column(
            "requires_review", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="NO ACTION"),
        sa.ForeignKeyConstraint(
            ["ledger_id", "evidence_bundle_id"],
            ["evidence_bundles.ledger_id", "evidence_bundles.id"],
            name="fk_transaction_proposals_ledger_bundle",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "document_extraction_id"],
            ["document_extractions.ledger_id", "document_extractions.id"],
            name="fk_transaction_proposals_ledger_extraction",
            ondelete="NO ACTION",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'superseded')",
            name="ck_transaction_proposals_status",
        ),
        sa.CheckConstraint(
            "origin IN ('evidence', 'natural_language', 'manual_assist')",
            name="ck_transaction_proposals_origin",
        ),
        sa.CheckConstraint(
            "overall_confidence >= 0 AND overall_confidence <= 1",
            name="ck_transaction_proposals_confidence",
        ),
        sa.CheckConstraint(
            "(status = 'accepted') = (accepted_at IS NOT NULL)",
            name="ck_transaction_proposals_accepted_at",
        ),
        sa.CheckConstraint(
            "(status = 'rejected') = (rejected_at IS NOT NULL)",
            name="ck_transaction_proposals_rejected_at",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(normalized_candidate) = 'object'",
            name="ck_transaction_proposals_candidate_object",
        ).ddl_if(dialect="postgresql"),
        *(
            sa.CheckConstraint(
                f"octet_length({field}::text) <= 4194304",
                name=f"ck_transaction_proposals_{field}_size",
            ).ddl_if(dialect="postgresql")
            for field in ("raw_model_output", "normalized_candidate")
        ),
    )
    op.create_index(
        "uq_transaction_proposals_pending_bundle",
        "transaction_proposals",
        ["evidence_bundle_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_transaction_proposals_ledger_id_id",
        "transaction_proposals",
        ["ledger_id", "id"],
    )
    op.create_index(
        "ix_transaction_proposals_ledger_extraction",
        "transaction_proposals",
        ["ledger_id", "document_extraction_id"],
    )


def downgrade() -> None:
    op.drop_table("transaction_proposals")
    with op.batch_alter_table("document_extractions") as batch:
        batch.drop_constraint("uq_document_extractions_ledger_id_id", type_="unique")
