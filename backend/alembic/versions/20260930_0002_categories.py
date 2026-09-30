"""Ledger-scoped categories needed by PEI-012 provisioning."""

import sqlalchemy as sa

from alembic import op

revision = "20260930_0002"
down_revision = "20260928_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("ledger_id", sa.Uuid(), sa.ForeignKey("ledgers.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("direction_scope", sa.String(16), nullable=False),
        sa.Column(
            "is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")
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
            "length(trim(name)) > 0", name="ck_categories_name_nonblank"
        ),
        sa.CheckConstraint(
            "direction_scope IN ('outflow', 'inflow', 'both')",
            name="ck_categories_direction_scope",
        ),
    )
    op.create_index(
        "ux_categories_ledger_lower_name",
        "categories",
        ["ledger_id", sa.text("lower(name)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_categories_ledger_lower_name", table_name="categories")
    op.drop_table("categories")
