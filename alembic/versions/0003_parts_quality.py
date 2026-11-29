"""Parts, quality cells and manifest resume.

Revision ID: 0003_parts_quality
Revises: 0002_import_jobs
Create Date: 2026-11-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_parts_quality"
down_revision: Union[str, Sequence[str], None] = "0002_import_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "price_batches",
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "price_source_rows",
        sa.Column("part_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.drop_constraint("uq_source_row", "price_source_rows", type_="unique")
    op.create_unique_constraint(
        "uq_source_row", "price_source_rows", ["batch_id", "kind", "part_id", "row_number"]
    )
    op.create_index("ix_source_part", "price_source_rows", ["batch_id", "part_id", "kind"])
    op.add_column(
        "price_import_issues",
        sa.Column("part_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "price_checks",
        sa.Column("part_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column("price_checks", sa.Column("cash_source", sa.String(length=255), nullable=True))
    op.add_column(
        "price_checks",
        sa.Column("cash_active_from", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_check_part", "price_checks", ["batch_id", "part_id"])
    op.create_index(
        "ix_check_cash_window",
        "price_checks",
        ["batch_id", "cash_source", "cash_active_from"],
    )
    op.create_table(
        "price_quality_days",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.String(length=64), nullable=False),
        sa.Column("store_id", sa.String(length=255), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("observed", sa.Integer(), nullable=False),
        sa.Column("comparable", sa.Integer(), nullable=False),
        sa.Column("missing_price", sa.Integer(), nullable=False),
        sa.Column("conflict", sa.Integer(), nullable=False),
        sa.Column("invalid", sa.Integer(), nullable=False),
        sa.Column("discrepancies", sa.Integer(), nullable=False),
        sa.Column("complaints", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("batch_id", "part_id", "store_id", "day", name="uq_quality_day"),
    )
    op.create_index("ix_quality_batch", "price_quality_days", ["batch_id", "store_id", "day"])
    op.create_table(
        "price_pair_blocks",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.String(length=64), nullable=False),
        sa.Column("store_id", sa.String(length=255), nullable=False),
        sa.Column("product_id", sa.String(length=255), nullable=False),
        sa.Column("reasons", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("batch_id", "store_id", "product_id", name="uq_pair_block"),
    )
    op.create_index("ix_pair_block_store", "price_pair_blocks", ["batch_id", "store_id"])
    op.create_table(
        "price_pair_states",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.String(length=64), nullable=False),
        sa.Column("store_id", sa.String(length=255), nullable=False),
        sa.Column("product_id", sa.String(length=255), nullable=False),
        sa.Column("label_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("cash_price", sa.Numeric(18, 2), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=True),
        sa.Column("check_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("batch_id", "store_id", "product_id", name="uq_pair_state"),
    )
    op.create_index("ix_pair_state_kind", "price_pair_states", ["batch_id", "kind"])
    op.create_table(
        "price_manifest_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("fingerprint", sa.String(length=128), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["price_batches.id"]),
        sa.UniqueConstraint("fingerprint", name="uq_manifest_job_fingerprint"),
    )
    op.create_table(
        "price_manifest_parts",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("part_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["price_manifest_jobs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("job_id", "part_key", name="uq_manifest_part"),
    )


def downgrade() -> None:
    op.drop_table("price_manifest_parts")
    op.drop_table("price_manifest_jobs")
    op.drop_index("ix_pair_state_kind", table_name="price_pair_states")
    op.drop_table("price_pair_states")
    op.drop_index("ix_pair_block_store", table_name="price_pair_blocks")
    op.drop_table("price_pair_blocks")
    op.drop_index("ix_quality_batch", table_name="price_quality_days")
    op.drop_table("price_quality_days")
    op.drop_index("ix_check_cash_window", table_name="price_checks")
    op.drop_index("ix_check_part", table_name="price_checks")
    op.drop_column("price_checks", "cash_active_from")
    op.drop_column("price_checks", "cash_source")
    op.drop_column("price_checks", "part_id")
    op.drop_column("price_import_issues", "part_id")
    op.drop_index("ix_source_part", table_name="price_source_rows")
    op.drop_constraint("uq_source_row", "price_source_rows", type_="unique")
    op.create_unique_constraint("uq_source_row", "price_source_rows", ["batch_id", "kind", "row_number"])
    op.drop_column("price_source_rows", "part_id")
    op.drop_column("price_batches", "published")
