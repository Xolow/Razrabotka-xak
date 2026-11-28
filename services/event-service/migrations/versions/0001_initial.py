"""Create events, registrations, their history, and transactional outbox."""

import sqlalchemy as sa
from alembic import op
from club.outbox import create_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("external_id", sa.String(100), unique=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("event_datetime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location", sa.String(300), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("organizer", sa.String(300), nullable=False),
        sa.Column("import_fingerprint", sa.String(64)),
        sa.Column("import_key", sa.String(150)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("capacity > 0", name="event_positive_capacity"),
    )
    op.create_index("ix_events_event_datetime", "events", ["event_datetime"])
    op.create_table(
        "registrations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("external_id", sa.String(100), unique=True),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column(
            "event_id", sa.Uuid(), sa.ForeignKey("events.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("import_fingerprint", sa.String(64)),
        sa.Column("import_key", sa.String(150)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("attended_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('REGISTERED', 'ATTENDED', 'CANCELLED')", name="registration_status"
        ),
        sa.CheckConstraint(
            "cancelled_at IS NULL OR status = 'CANCELLED'", name="registration_cancellation_date"
        ),
        sa.CheckConstraint(
            "attended_at IS NULL OR status = 'ATTENDED'", name="registration_attendance_date"
        ),
    )
    op.create_index(
        "uq_registrations_active_event_student",
        "registrations",
        ["event_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('REGISTERED', 'ATTENDED')"),
    )
    op.create_index("ix_registrations_student_id", "registrations", ["student_id"])
    op.create_index("ix_registrations_event_status", "registrations", ["event_id", "status"])
    op.create_table(
        "registration_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "registration_id",
            sa.Uuid(),
            sa.ForeignKey("registrations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("previous_status", sa.String(10)),
        sa.Column("new_status", sa.String(10), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(300), nullable=False),
        sa.CheckConstraint(
            "previous_status IN ('REGISTERED', 'ATTENDED', 'CANCELLED')",
            name="history_previous_status",
        ),
        sa.CheckConstraint(
            "new_status IN ('REGISTERED', 'ATTENDED', 'CANCELLED')",
            name="history_new_status",
        ),
    )
    op.create_index(
        "ix_registration_history_registration_id", "registration_history", ["registration_id"]
    )
    create_outbox_table()


def downgrade() -> None:
    op.drop_table("outbox_events")
    op.drop_table("registration_history")
    op.drop_table("registrations")
    op.drop_table("events")
