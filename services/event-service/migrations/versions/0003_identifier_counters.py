"""Continue public numbering after the identifiers in the existing database."""

from alembic import op
from club.identifiers import create_identifier_counters

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_identifier_counters({"МП-": "events", "РЕГ-": "registrations"})


def downgrade() -> None:
    op.drop_table("identifier_counters")
