"""Legacy price-control tables.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "price_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("fingerprint", sa.String(length=128), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("print_delay_minutes", sa.Integer(), nullable=False),
        sa.Column("timezone", sa.String(length=128), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.CheckConstraint("print_delay_minutes >= 0", name="ck_batch_print_delay"),
        sa.UniqueConstraint("fingerprint", name="uq_price_batches_fingerprint"),
    )
    op.create_table(
        "price_source_rows",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True, nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("store_id", sa.String(length=255), nullable=False),
        sa.Column("product_id", sa.String(length=255), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.CheckConstraint("row_number > 0", name="ck_source_row_number"),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("batch_id", "kind", "row_number", name="uq_source_row"),
    )
    op.create_index("ix_price_source_rows_batch_id", "price_source_rows", ["batch_id"])
    op.create_index(
        "ix_source_pair_time",
        "price_source_rows",
        ["batch_id", "store_id", "product_id", "occurred_at"],
    )
    op.create_table(
        "price_import_issues",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True, nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=128), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_price_import_issues_batch_id", "price_import_issues", ["batch_id"])
    op.create_table(
        "price_checks",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.String(length=255), nullable=False),
        sa.Column("product_id", sa.String(length=255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("risk", sa.String(length=64), nullable=False),
        sa.Column("label_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("cash_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("label_type", sa.String(length=128), nullable=True),
        sa.Column("label_row", sa.Integer(), nullable=True),
        sa.Column("cash_row", sa.Integer(), nullable=True),
        sa.Column("complaint_ids", sa.JSON(), nullable=False),
        sa.Column("recommendation", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_check_interval"
        ),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_price_checks_batch_id", "price_checks", ["batch_id"])
    op.create_index("ix_check_batch_status", "price_checks", ["batch_id", "status"])
    op.create_index("ix_check_pair", "price_checks", ["batch_id", "store_id", "product_id"])
    op.create_table(
        "price_check_events",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True, nullable=False),
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("previous_status", sa.String(length=64), nullable=False),
        sa.Column("new_status", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["check_id"], ["price_checks.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_price_check_events_check_id", "price_check_events", ["check_id"])


def downgrade() -> None:
    op.drop_table("price_check_events")
    op.drop_table("price_checks")
    op.drop_table("price_import_issues")
    op.drop_table("price_source_rows")
    op.drop_table("price_batches")
