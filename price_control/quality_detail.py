"""Page through daily price quality in PostgreSQL."""

from sqlalchemy import text

DETAIL = text("""
WITH blocked AS (
    SELECT b.product_id, b.part_id,
        coalesce(events.has_invalid, false) OR
            (b.events IS NULL AND 'invalid' = ANY(string_to_array(b.reasons, ','))) AS invalid,
        coalesce(events.has_conflict, false) OR
            (b.events IS NULL AND 'conflict' = ANY(string_to_array(b.reasons, ','))) AS conflict,
        coalesce(events.dated, false) AS dated,
        coalesce(events.evidence, '[]'::json) AS block_events
    FROM price_pair_blocks b
    CROSS JOIN LATERAL (
        SELECT bool_or(event->>'reason' = 'invalid') AS has_invalid,
            bool_or(event->>'reason' = 'conflict') AS has_conflict,
            bool_or(event->>'occurred_at' IS NOT NULL) AS dated,
            json_agg(event ORDER BY event->>'source', (event->>'row_number')::int) AS evidence
        FROM json_array_elements(b.events) AS event
        WHERE event->>'occurred_at' IS NULL
            OR CAST(event->>'occurred_at' AS timestamptz) <= :cutoff
    ) events
    WHERE b.batch_id = :batch_id AND b.store_id = :store_id
),
latest AS (
    SELECT DISTINCT ON (r.product_id, r.kind)
        r.product_id, r.kind, r.row_number, r.part_id,
        CAST(r.data->>(CASE WHEN r.kind = 'labels' THEN 'price_label' ELSE 'cash_price' END)
             AS numeric) AS price
    FROM price_source_rows r
    WHERE r.batch_id = :batch_id AND r.store_id = :store_id
        AND r.occurred_at <= :cutoff AND r.kind IN ('labels', 'cash_prices')
        AND (
            CAST(:reason AS text) IS DISTINCT FROM 'invalid'
                AND CAST(:reason AS text) IS DISTINCT FROM 'conflict'
            OR EXISTS (SELECT 1 FROM blocked b WHERE b.product_id = r.product_id
                AND (b.invalid OR b.conflict))
        )
    ORDER BY r.product_id, r.kind, r.occurred_at DESC, r.id DESC
),
observed AS (
    SELECT product_id FROM latest
    UNION
    SELECT product_id FROM blocked WHERE dated
),
classified AS (
    SELECT p.product_id, l.price AS label_price, c.price AS cash_price,
        l.row_number AS label_row, c.row_number AS cash_row,
        coalesce(nullif(l.part_id, ''), nullif(c.part_id, ''), b.part_id, '') AS part_id,
        coalesce(b.block_events, '[]'::json) AS block_events,
        array_remove(ARRAY[
            CASE WHEN b.invalid THEN 'invalid' END,
            CASE WHEN b.conflict THEN 'conflict' END,
            CASE WHEN l.row_number IS NULL OR c.row_number IS NULL THEN 'missing_price' END
        ], NULL) AS problems
    FROM observed p
    LEFT JOIN latest l ON l.product_id = p.product_id AND l.kind = 'labels'
    LEFT JOIN latest c ON c.product_id = p.product_id AND c.kind = 'cash_prices'
    LEFT JOIN blocked b ON b.product_id = p.product_id
),
matched AS (
    SELECT *, coalesce(problems[1], 'comparable') AS primary_reason,
        coalesce(cardinality(problems) = 0 AND label_price <> cash_price, false) AS discrepancy
    FROM classified
    WHERE CAST(:reason AS text) IS NULL
        OR (:reason = 'discrepancy' AND cardinality(problems) = 0 AND label_price <> cash_price)
        OR :reason = coalesce(problems[1], 'comparable')
),
page AS (
    SELECT * FROM matched ORDER BY primary_reason, product_id OFFSET :offset LIMIT :limit
),
total AS (
    SELECT count(*) AS matches FROM matched
)
SELECT page.*, total.matches, complaints.n AS complaints
FROM total
LEFT JOIN page ON true
CROSS JOIN LATERAL (
    SELECT count(*) AS n FROM price_source_rows r
    WHERE r.batch_id = :batch_id AND r.store_id = :store_id AND r.product_id = page.product_id
        AND r.kind = 'complaints' AND r.occurred_at <= :cutoff
) complaints
ORDER BY page.primary_reason, page.product_id
""")


async def read_quality_detail(session, batch_id, store_id, cutoff, reason, offset, limit):
    rows = (
        await session.execute(
            DETAIL,
            {
                "batch_id": batch_id,
                "store_id": store_id,
                "cutoff": cutoff,
                "reason": reason,
                "offset": offset,
                "limit": limit,
            },
        )
    ).mappings().all()
    return rows[0]["matches"], [
        {
            "store_id": store_id,
            "product_id": row["product_id"],
            "primary": row["primary_reason"],
            "reasons": row["problems"] or ["comparable"],
            "label_price": row["label_price"],
            "cash_price": row["cash_price"],
            "label_row": row["label_row"],
            "cash_row": row["cash_row"],
            "part_id": row["part_id"],
            "block_events": row["block_events"],
            "complaints": row["complaints"],
            "discrepancy": row["discrepancy"],
        }
        for row in rows
        if row["product_id"] is not None
    ]
