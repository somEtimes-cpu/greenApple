"""Keep one JPEG per page and a JPEG preview instead of three copies."""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0029"
down_revision = "20261129_0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Additive only. Existing files keep their older copies until the idempotent
    # conversion (`python -m app.evidence.convert`) replaces them.
    with op.batch_alter_table("evidence_files") as batch:
        batch.add_column(sa.Column("image_storage_key", sa.String(1024), nullable=True))
        batch.add_column(
            sa.Column("preview_storage_key", sa.String(1024), nullable=True)
        )
        batch.add_column(sa.Column("byte_size_image", sa.BigInteger(), nullable=True))
        batch.create_check_constraint(
            "ck_evidence_files_image_with_preview",
            "(image_storage_key IS NULL) = (preview_storage_key IS NULL)",
        )
        batch.create_check_constraint(
            "ck_evidence_files_byte_size_image_nonnegative", "byte_size_image >= 0"
        )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM evidence_files WHERE image_storage_key IS NOT NULL LIMIT 1"
        )
    ):
        raise RuntimeError("Converted receipt images exist; downgrade would lose them")
    with op.batch_alter_table("evidence_files") as batch:
        batch.drop_constraint(
            "ck_evidence_files_byte_size_image_nonnegative", type_="check"
        )
        batch.drop_constraint("ck_evidence_files_image_with_preview", type_="check")
        batch.drop_column("byte_size_image")
        batch.drop_column("preview_storage_key")
        batch.drop_column("image_storage_key")
