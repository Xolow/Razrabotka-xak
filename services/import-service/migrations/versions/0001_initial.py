import sqlalchemy as sa
from alembic import op
from club.outbox import create_outbox_table

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("imported_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "dispatch_after",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("publish_errors", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_reason", sa.String(300)),
        sa.CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')"),
        sa.CheckConstraint("file_type IN ('students', 'events', 'registrations')"),
        sa.CheckConstraint("processed_rows = imported_rows + duplicate_rows + error_count"),
        sa.CheckConstraint("processed_rows BETWEEN 0 AND total_rows"),
    )
    op.create_index(
        "ix_import_jobs_dispatch",
        "import_jobs",
        ["dispatch_after", "created_at"],
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_table(
        "import_errors",
        sa.Column(
            "job_id",
            sa.Uuid(),
            sa.ForeignKey("import_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("row_number", sa.Integer(), primary_key=True),
        sa.Column("external_id", sa.String(100)),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("conflicting_external_id", sa.String(100)),
    )
    create_outbox_table()


def downgrade():
    op.drop_table("outbox_events")
    op.drop_table("import_errors")
    op.drop_table("import_jobs")
