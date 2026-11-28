"""Give existing students without a public identifier a number."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        WITH numbered AS (
            SELECT id,
                   (SELECT last_value FROM identifier_counters WHERE prefix = 'СТ-')
                   + row_number() OVER (ORDER BY created_at, id) AS number
            FROM students
            WHERE external_id IS NULL
        ), updated AS (
            UPDATE students
            SET external_id = 'СТ-' || lpad(numbered.number::text,
                                              greatest(3, length(numbered.number::text)), '0')
            FROM numbered
            WHERE students.id = numbered.id
            RETURNING numbered.number
        )
        UPDATE identifier_counters
        SET last_value = greatest(last_value, coalesce((SELECT max(number) FROM updated), 0))
        WHERE prefix = 'СТ-'
    """)


def downgrade() -> None:
    # Issued public identifiers can already appear in exports and must remain stable.
    pass
