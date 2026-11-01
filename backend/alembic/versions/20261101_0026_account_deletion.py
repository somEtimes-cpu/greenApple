"""Expand account deletion audit/cleanup and allow erased historical actors."""

import sqlalchemy as sa

from alembic import op

revision = "20261101_0026"
down_revision = "20261101_0024"
branch_labels = None
depends_on = None

ACTORS = (
    ("transactions", "created_by_user_id"),
    ("evidence_bundles", "created_by_user_id"),
    ("reimbursement_groups", "created_by_user_id"),
    ("transaction_relations", "created_by_user_id"),
    ("correction_events", "user_id"),
)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "mfa_required", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_table(
        "deletion_tombstones",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_hash", sa.String(64), unique=True),
        sa.Column("subject_hash", sa.String(64), unique=True),
        sa.Column(
            "counts",
            sa.JSON().with_variant(sa.dialects.postgresql.JSONB, "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "(ledger_hash IS NULL) <> (subject_hash IS NULL)",
            name="ck_deletion_tombstones_subject",
        ),
    )
    op.create_table(
        "evidence_deletions",
        sa.Column("key", sa.String(1024), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_evidence_deletions_ledger_id", "evidence_deletions", ["ledger_id"]
    )
    op.create_index(
        "ix_evidence_deletions_retry",
        "evidence_deletions",
        ["attempts", "created_at", "key"],
    )
    for table, column in ACTORS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=sa.Uuid(), nullable=True)
    with op.batch_alter_table("user_category_preferences") as batch:
        batch.drop_constraint("ck_category_preferences_user", type_="check")
        batch.create_check_constraint(
            "ck_category_preferences_user", "source <> 'user' OR confidence = 1"
        )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text("SELECT 1 FROM users WHERE mfa_required = true LIMIT 1")
    ):
        raise RuntimeError("Required MFA policy prevents downgrade")
    for table in ("deletion_tombstones", "evidence_deletions"):
        if connection.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                "Retain deletion audit and pending cleanup before downgrade"
            )
    for table, column in (*ACTORS, ("user_category_preferences", "created_by_user_id")):
        predicate = (
            " AND source = 'user'" if table == "user_category_preferences" else ""
        )
        if connection.scalar(
            sa.text(f"SELECT 1 FROM {table} WHERE {column} IS NULL{predicate} LIMIT 1")
        ):
            raise RuntimeError("Erased historical actors prevent downgrade")
    with op.batch_alter_table("user_category_preferences") as batch:
        batch.drop_constraint("ck_category_preferences_user", type_="check")
        batch.create_check_constraint(
            "ck_category_preferences_user",
            "source <> 'user' OR (confidence = 1 AND created_by_user_id IS NOT NULL)",
        )
    for table, column in ACTORS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=sa.Uuid(), nullable=False)
    op.drop_table("evidence_deletions")
    op.drop_table("deletion_tombstones")
    op.drop_column("users", "mfa_required")
