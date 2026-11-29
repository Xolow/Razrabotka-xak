"""Store manifest import statistics per part.

Revision ID: 0005_manifest_part_stats
Revises: 0004_price_block_events
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_manifest_part_stats"
down_revision = "0004_price_block_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("price_manifest_parts", sa.Column("counts", sa.JSON(), nullable=True))
    op.add_column("price_manifest_parts", sa.Column("metrics", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("price_manifest_parts", "metrics")
    op.drop_column("price_manifest_parts", "counts")
