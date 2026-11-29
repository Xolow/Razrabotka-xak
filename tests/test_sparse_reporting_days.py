from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from price_control.features import heatmap, reporting_days
from price_control.rules import quality_snapshot
from price_control.service import _heatmap_aggregated, _quality_frame
from price_control.storage import Batch, Check, Database, SourceRow


def test_reporting_calendar_stays_daily_until_span_exceeds_366_days():
    first = date(2020, 1, 1)
    dense_cutoff = datetime(2020, 12, 31, 12, tzinfo=UTC)
    sparse_cutoff = datetime(2021, 1, 1, 12, tzinfo=UTC)

    dense = reporting_days([first], timezone="UTC", as_of=dense_cutoff)
    sparse = reporting_days([first, date(2020, 6, 1)], timezone="UTC", as_of=sparse_cutoff)

    assert len(dense) == 366
    assert sparse == [first, date(2020, 6, 1), date(2021, 1, 1)]


def test_quality_snapshot_uses_sparse_observation_dates_and_cutoff():
    observations = [
        datetime(1900, 1, 2, 10, tzinfo=UTC),
        datetime(1950, 6, 3, 10, tzinfo=UTC),
        datetime(2099, 7, 4, 10, tzinfo=UTC),
    ]
    complaint_at = datetime(1960, 8, 9, 10, tzinfo=UTC)
    labels = [
        {
            "store_id": "S1",
            "product_id": "P1",
            "changed_at": moment,
            "price_label": "10.00",
            "row_number": index,
        }
        for index, moment in enumerate(observations, start=1)
    ]
    cash = [
        {
            "store_id": "S1",
            "product_id": "P1",
            "active_from": moment,
            "cash_price": "10.00",
            "row_number": index,
        }
        for index, moment in enumerate(observations, start=1)
    ]

    cells = quality_snapshot(
        labels,
        cash,
        [{"store_id": "S1", "product_id": "P1", "complaint_time": complaint_at}],
        invalid_pairs=set(),
        conflict_pairs=set(),
        timezone="UTC",
        as_of=observations[-1],
    )

    assert [cell["day"] for cell in cells] == [
        "1900-01-02",
        "1950-06-03",
        "1960-08-09",
        "2099-07-04",
    ]
    assert all(cell["observed"] == 1 for cell in cells)
    assert cells[2]["complaints"] == 1


def test_quality_frame_does_not_reinflate_sparse_stored_cells():
    batch = SimpleNamespace(
        metrics={"S1": {}, "S2": {}},
        timezone="UTC",
        as_of=datetime(2099, 7, 4, 12, tzinfo=UTC),
    )
    dates = ("1900-01-02", "1950-06-03", "2099-07-04")
    cells = {("S1", day): {"day": day, "state": "measured"} for day in (dates[0], dates[-1])}
    cells[("S2", dates[1])] = {"day": dates[1], "state": "measured"}

    result = _quality_frame(batch, cells, set())

    assert result["days"] == [*dates]
    assert len(result["rows"][0]["cells"]) == 3
    s1_row = next(row for row in result["rows"] if row["store_id"] == "S1")
    assert s1_row["cells"][1]["state"] == "no_data"


def test_python_heatmap_uses_sparse_source_diagnostic_and_cutoff_dates():
    source_moments = {
        "S1": [
            datetime(1900, 1, 2, 10, tzinfo=UTC),
            datetime(1950, 6, 3, 10, tzinfo=UTC),
        ]
    }
    check = SimpleNamespace(
        store_id="S1",
        product_id="P1",
        reason_codes=["price_difference"],
        started_at=datetime(2090, 4, 5, 10, tzinfo=UTC),
        ended_at=None,
    )

    result = heatmap(
        [check],
        source_moments,
        timezone="UTC",
        as_of=datetime(2099, 7, 4, 12, tzinfo=UTC),
    )

    assert result["days"] == ["1900-01-02", "1950-06-03", "2090-04-05", "2099-07-04"]
    assert len(result["rows"][0]["cells"]) == 4


@pytest.mark.integration
async def test_aggregated_sparse_heatmap_matches_python_sparse_calendar(
    manifest_test_database_url,
):
    engine = Database(manifest_test_database_url)
    batch_id = None
    zone = ZoneInfo("UTC")
    source_moments = [
        datetime(1900, 1, 2, 10, tzinfo=zone),
        datetime(1950, 6, 3, 10, tzinfo=zone),
        datetime(2099, 7, 4, 10, tzinfo=zone),
    ]
    as_of = datetime(2099, 7, 4, 12, tzinfo=zone)
    try:
        async with engine.sessions() as session:
            batch = Batch(
                fingerprint=f"sparse-heatmap-{uuid4().hex}",
                uploaded_at=datetime.now(UTC),
                as_of=as_of,
                print_delay_minutes=120,
                timezone="UTC",
                counts={"labels": 3, "checks": 1},
                metrics={},
                published=False,
            )
            session.add(batch)
            await session.flush()
            batch_id = batch.id
            session.add_all(
                SourceRow(
                    batch_id=batch.id,
                    kind="labels",
                    part_id="R00000000",
                    row_number=index,
                    store_id="S1",
                    product_id=f"P{index}",
                    occurred_at=moment,
                    data={},
                )
                for index, moment in enumerate(source_moments, start=1)
            )
            diagnostic_at = datetime(2090, 4, 5, 10, tzinfo=zone)
            check = Check(
                batch_id=batch.id,
                store_id="S1",
                product_id="P4",
                started_at=diagnostic_at,
                ended_at=None,
                reason_codes=["price_difference"],
                risk="high",
                complaint_ids=[],
                recommendation="Проверить",
                detected_at=as_of,
                evidence={},
            )
            session.add(check)
            await session.flush()

            actual = await _heatmap_aggregated(session, batch)
            expected = heatmap(
                [check],
                {"S1": source_moments},
                timezone="UTC",
                as_of=as_of,
            )

            assert actual == expected
            assert actual["days"] == [
                "1900-01-02",
                "1950-06-03",
                "2090-04-05",
                "2099-07-04",
            ]
            await session.rollback()
    finally:
        if batch_id is not None:
            async with engine.sessions() as session:
                batch = await session.get(Batch, batch_id)
                if batch is not None:
                    await session.delete(batch)
                    await session.commit()
        await engine.close()
