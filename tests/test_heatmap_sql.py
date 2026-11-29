"""Aggregated heatmap matches the in-memory rule on a small batch."""

from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from price_control.features import heatmap
from price_control.service import _heatmap_aggregated
from price_control.storage import Batch, Check, Database, SourceRow

MOSCOW = ZoneInfo("Europe/Moscow")
AS_OF = datetime(2026, 4, 3, 12, tzinfo=MOSCOW)
TEST_URL = "postgresql+asyncpg://price:price_control_local@127.0.0.1:5432/price_control_test"


def _moment(day: int, hour: int) -> datetime:
    return datetime(2026, 4, day, hour, tzinfo=MOSCOW)


async def test_aggregated_heatmap_matches_the_python_rule():
    engine = Database(TEST_URL)
    batch_id = None
    try:
        async with engine.sessions() as session:
            batch = Batch(
                fingerprint=f"heatmap-{uuid4().hex}",
                uploaded_at=datetime.now(UTC),
                as_of=AS_OF,
                print_delay_minutes=120,
                timezone="Europe/Moscow",
                counts={"labels": 3, "checks": 3},
                metrics={},
                published=False,
            )
            session.add(batch)
            await session.flush()
            batch_id = batch.id
            session.add_all(
                [
                    SourceRow(
                        batch_id=batch.id,
                        kind="labels",
                        part_id="a",
                        row_number=1,
                        store_id="A",
                        product_id="P1",
                        occurred_at=_moment(1, 8),
                        data={},
                    ),
                    SourceRow(
                        batch_id=batch.id,
                        kind="labels",
                        part_id="a",
                        row_number=2,
                        store_id="A",
                        product_id="P2",
                        occurred_at=_moment(3, 8),
                        data={},
                    ),
                    SourceRow(
                        batch_id=batch.id,
                        kind="cash_prices",
                        part_id="b",
                        row_number=1,
                        store_id="B",
                        product_id="Q",
                        occurred_at=_moment(2, 8),
                        data={},
                    ),
                ]
            )
            checks = [
                Check(
                    batch_id=batch.id,
                    store_id="A",
                    product_id="P1",
                    started_at=_moment(1, 9),
                    ended_at=_moment(2, 0),
                    reason_codes=["price_difference"],
                    risk="high",
                    complaint_ids=[],
                    recommendation="Проверить",
                    detected_at=AS_OF,
                    evidence={},
                ),
                Check(
                    batch_id=batch.id,
                    store_id="A",
                    product_id="P2",
                    started_at=_moment(1, 10),
                    ended_at=None,
                    reason_codes=["price_difference", "print_late"],
                    risk="medium",
                    complaint_ids=[],
                    recommendation="Проверить",
                    detected_at=AS_OF,
                    evidence={},
                ),
                Check(
                    batch_id=batch.id,
                    store_id="A",
                    product_id="P3",
                    started_at=_moment(1, 11),
                    ended_at=None,
                    reason_codes=["print_late"],
                    risk="low",
                    complaint_ids=[],
                    recommendation="Проверить",
                    detected_at=AS_OF,
                    evidence={},
                ),
            ]
            session.add_all(checks)
            await session.flush()
            aggregated = await _heatmap_aggregated(session, batch)
            moments = {
                "A": [_moment(1, 8), _moment(3, 8)],
                "B": [_moment(2, 8)],
            }
            expected = heatmap(checks, moments, timezone="Europe/Moscow", as_of=AS_OF)
            assert aggregated == expected
            await session.rollback()
    finally:
        if batch_id is not None:
            async with engine.sessions() as session:
                batch = await session.get(Batch, batch_id)
                if batch is not None:
                    await session.delete(batch)
                    await session.commit()
        await engine.close()
