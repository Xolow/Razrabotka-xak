"""Hide published historical batches containing malformed identifiers.

Revision ID: 0006_archive_invalid_identifiers
Revises: 0005_manifest_part_stats
"""

from alembic import op

revision = "0006_archive_invalid_identifiers"
down_revision = "0005_manifest_part_stats"
branch_labels = None
depends_on = None


def _invalid(column: str) -> str:
    # Do not reject ordinary identifiers such as STORE-1 or C-123.
    value = f"btrim({column})"
    return (
        f"({value} = '' OR upper({value}) IN ('NULL', 'UNKNOWN', 'NONE', 'N/A', 'NAN') "
        f"OR {value} ~ '^[+-][0-9]+([.,][0-9]+)?$' "
        f"OR {value} ~ '^[0-9]+[.,][0-9]+$' OR {value} ~ '^0+$')"
    )


def _invalid_pair(alias: str) -> str:
    return f"{_invalid(alias + '.store_id')} OR {_invalid(alias + '.product_id')}"


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE price_batches AS batch
        SET published = false,
            counts = (batch.counts::jsonb || '{{"archived_invalid_identifiers": true}}'::jsonb)::json
        WHERE batch.published IS TRUE
          AND NOT (batch.counts::jsonb ? 'archived_invalid_identifiers')
          AND (
            EXISTS (
              SELECT 1 FROM price_source_rows AS source
              WHERE source.batch_id = batch.id
                AND ({_invalid_pair('source')}
                  OR (source.kind = 'complaints' AND source.data->>'case_id' IS NOT NULL
                      AND {_invalid("source.data->>'case_id'")}))
            )
            OR EXISTS (SELECT 1 FROM price_checks AS finding
                       WHERE finding.batch_id = batch.id AND ({_invalid_pair('finding')}))
            OR EXISTS (SELECT 1 FROM price_pair_blocks AS block
                       WHERE block.batch_id = batch.id AND ({_invalid_pair('block')}))
            OR EXISTS (SELECT 1 FROM price_pair_states AS state
                       WHERE state.batch_id = batch.id AND ({_invalid_pair('state')}))
          )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE price_batches
        SET published = true,
            counts = (counts::jsonb - 'archived_invalid_identifiers')::json
        WHERE published IS FALSE
          AND counts::jsonb @> '{"archived_invalid_identifiers": true}'::jsonb
        """
    )
