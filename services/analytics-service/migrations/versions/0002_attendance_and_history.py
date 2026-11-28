import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("event_projection", sa.Column("attendance_closed_at", sa.DateTime(timezone=True)))
    op.add_column("export_jobs", sa.Column("history_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("export_jobs", "history_at")
    op.drop_column("event_projection", "attendance_closed_at")
