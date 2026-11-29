"""Persist the timestamp and source reference of a price block.

Revision ID: 0004_price_block_events
Revises: 0003_parts_quality
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_price_block_events"
down_revision = "0003_parts_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("price_pair_blocks", sa.Column("events", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("price_pair_blocks", "events")
