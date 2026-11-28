"""Create students and their transactional outbox."""

import sqlalchemy as sa
from alembic import op
from club.outbox import create_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "students",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("external_id", sa.String(100), unique=True),
        sa.Column("full_name", sa.String(300), nullable=False),
        sa.Column("group_name", sa.String(100), nullable=False),
        sa.Column("contact", sa.String(500), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("import_fingerprint", sa.String(64)),
        sa.Column("import_key", sa.String(150)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_students_group_name", "students", ["group_name"])
    create_outbox_table()


def downgrade() -> None:
    op.drop_table("outbox_events")
    op.drop_table("students")
