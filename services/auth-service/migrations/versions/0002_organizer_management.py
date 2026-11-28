import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "organizers",
        sa.Column("can_manage_organizers", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_auth_sessions_organizer_id", "auth_sessions", ["organizer_id"])


def downgrade():
    op.drop_index("ix_auth_sessions_organizer_id", table_name="auth_sessions")
    op.drop_column("organizers", "can_manage_organizers")
