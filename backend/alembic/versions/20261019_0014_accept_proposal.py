"""Add nullable, same-ledger acceptance provenance; no backfill.

Retain on application rollback. Downgrade preserves money but loses provenance;
only run it on disposable databases or with separate authorization.
"""

import sqlalchemy as sa

from alembic import op

revision = "20261019_0014"
down_revision = "20261019_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transaction_proposals") as batch:
        batch.create_unique_constraint(
            "uq_transaction_proposals_ledger_id_id", ["ledger_id", "id"]
        )
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(
            sa.Column("created_from_proposal_id", sa.Uuid(), nullable=True)
        )
        batch.create_foreign_key(
            "fk_transactions_ledger_proposal",
            "transaction_proposals",
            ["ledger_id", "created_from_proposal_id"],
            ["ledger_id", "id"],
            ondelete="NO ACTION",
        )
    op.create_index(
        "uq_transactions_created_from_proposal",
        "transactions",
        ["created_from_proposal_id"],
        unique=True,
        postgresql_where=sa.text("created_from_proposal_id IS NOT NULL"),
        sqlite_where=sa.text("created_from_proposal_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_transactions_created_from_proposal", table_name="transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_constraint("fk_transactions_ledger_proposal", type_="foreignkey")
        batch.drop_column("created_from_proposal_id")
    with op.batch_alter_table("transaction_proposals") as batch:
        batch.drop_constraint("uq_transaction_proposals_ledger_id_id", type_="unique")
