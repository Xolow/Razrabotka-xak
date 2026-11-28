import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def timestamp(name, *, nullable=False, default=None):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def upgrade():
    op.create_table(
        "student_projection",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("archived", sa.Boolean(), nullable=False),
        timestamp("updated_at"),
    )
    op.create_table(
        "event_projection",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("external_id", sa.String(120)),
        sa.Column("title", sa.String(500), nullable=False),
        timestamp("event_datetime"),
        sa.Column("location", sa.String(500), nullable=False),
        sa.Column("organizer", sa.String(500), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        timestamp("updated_at"),
    )
    op.create_index("ix_event_projection_event_datetime", "event_projection", ["event_datetime"])
    op.create_table(
        "registration_projection",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("external_id", sa.String(120)),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        timestamp("updated_at"),
    )
    op.create_index("ix_registration_projection_event_id", "registration_projection", ["event_id"])
    op.create_table(
        "processed_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        timestamp("processed_at", default=sa.func.now()),
    )
    op.create_table(
        "export_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("event_id", sa.Uuid()),
        timestamp("as_of"),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("file", sa.LargeBinary()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        timestamp("dispatch_after", default=sa.func.now()),
        timestamp("created_at", default=sa.func.now()),
        timestamp("finished_at", nullable=True),
    )
    op.create_index(
        "ix_export_pending",
        "export_jobs",
        ["dispatch_after"],
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade():
    for table in (
        "export_jobs",
        "processed_events",
        "registration_projection",
        "event_projection",
        "student_projection",
    ):
        op.drop_table(table)
