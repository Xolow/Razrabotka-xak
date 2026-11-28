"""Store attendance closure and audit attendance changes."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("attendance_closed_at", sa.DateTime(timezone=True)))
    op.add_column("registration_history", sa.Column("reason", sa.String(300)))
    op.create_table(
        "event_attendance_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "event_id", sa.Uuid(), sa.ForeignKey("events.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(300), nullable=False),
        sa.Column("reason", sa.String(300)),
        sa.CheckConstraint("action IN ('CLOSED', 'REOPENED')", name="event_attendance_action"),
    )
    op.create_index(
        "ix_event_attendance_history_event_id", "event_attendance_history", ["event_id"]
    )


def downgrade() -> None:
    op.drop_table("event_attendance_history")
    op.drop_column("registration_history", "reason")
    op.drop_column("events", "attendance_closed_at")
