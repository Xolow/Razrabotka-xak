"""Continue student numbering after identifiers in the existing database."""

from alembic import op
from club.identifiers import create_identifier_counters

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_identifier_counters({"СТ-": "students"})


def downgrade() -> None:
    op.drop_table("identifier_counters")
