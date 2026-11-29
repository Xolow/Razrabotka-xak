"""Import jobs and the transactional outbox.

Revision ID: 0002_import_jobs
Revises: 0001_baseline
Create Date: 2026-11-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_import_jobs"
down_revision: Union[str, Sequence[str], None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("fingerprint", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("phase", sa.String(length=32), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("delivery_generation", sa.Integer(), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("print_delay_minutes", sa.Integer(), nullable=False),
        sa.Column("timezone", sa.String(length=128), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("trace_context", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_import_job_status",
        ),
        sa.CheckConstraint(
            "phase IN ('queued', 'parsing', 'analyzing', 'saving', 'completed')",
            name="ck_import_job_phase",
        ),
        sa.CheckConstraint("attempt >= 0", name="ck_import_job_attempt"),
        sa.CheckConstraint(
            "status <> 'succeeded' OR batch_id IS NOT NULL",
            name="ck_import_job_success",
        ),
        sa.CheckConstraint(
            "status <> 'running' OR (run_id IS NOT NULL AND lease_until IS NOT NULL)",
            name="ck_import_job_running",
        ),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], name="fk_import_job_batch"),
        sa.UniqueConstraint("fingerprint", name="uq_import_job_fingerprint"),
    )
    op.create_index("ix_import_jobs_batch_id", "import_jobs", ["batch_id"])
    op.create_index("ix_import_job_created", "import_jobs", ["created_at", "id"])
    op.create_index("ix_import_job_lease", "import_jobs", ["status", "lease_until"])
    op.create_index("ix_import_job_ready", "import_jobs", ["status", "next_run_at"])
    op.create_table(
        "import_outbox",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True, nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["import_jobs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("job_id", "generation", name="uq_outbox_generation"),
    )
    op.create_index("ix_outbox_pending", "import_outbox", ["published_at", "lease_until"])


def downgrade() -> None:
    op.drop_table("import_outbox")
    op.drop_table("import_jobs")
