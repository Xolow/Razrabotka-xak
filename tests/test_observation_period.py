from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from price_control.inputs import HEADERS, parse_part_files, parse_sources
from price_control.observation import make_period, validate_observations

MOSCOW = ZoneInfo("Europe/Moscow")


def sources(**rows):
    return {
        kind: (f"{kind}.csv", (",".join(header) + "\n" + rows.get(kind, "")).encode())
        for kind, header in HEADERS.items()
    }


def test_inclusive_local_boundary_and_utc_cutoff_on_dst_day():
    berlin = ZoneInfo("Europe/Berlin")
    period = make_period("2026-03-29", date(2026, 3, 29))
    starts = datetime(2026, 3, 28, 23, tzinfo=UTC)
    assert period.contains(starts, berlin)
    assert not period.contains(starts - timedelta(microseconds=1), berlin)
    assert period.cutoff(berlin) == datetime(2026, 3, 29, 21, 59, 59, 999999, tzinfo=UTC)
    assert period.contains(period.cutoff(berlin), berlin)
    assert not period.contains(period.cutoff(berlin) + timedelta(microseconds=1), berlin)
    assert period.payload() == {"start": "2026-03-29", "end": "2026-03-29"}
    assert make_period(None, None) is None


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-04-01", None),
        ("2026-04-02", "2026-04-01"),
        ("20260401", "2026-04-02"),
        ("2026-W14-3", "2026-04-02"),
        ("2026-04-01T00:00:00", "2026-04-02"),
        (datetime(2026, 4, 1), "2026-04-02"),
    ],
)
def test_requires_both_strict_iso_local_dates_in_order(start, end):
    with pytest.raises(ValueError):
        make_period(start, end)


def test_filters_primary_times_before_blocking_or_deduplicating_and_clears_print():
    exported = sources(
        labels=(
            "S,P,10,regular,2026-04-01T00:00:00+03:00,2099-12-31T23:59:00+03:00,L\n"
            "S,P,bad,regular,2099-12-31T23:59:00+03:00,,L\n"
            "S,Q,12,regular,bad-date,,L\n"
        ),
        cash_prices=(
            "S,P,12,2026-04-01T23:59:59.999999+03:00,PL\nS,P,bad,2026-04-01T21:00:00Z,PL\n"
        ),
        complaints=(
            "C1,S,P,1900-01-01T09:00:00+03:00,old\nC1,S,P,2026-04-01T09:00:00+03:00,current\n"
        ),
    )
    period = make_period("2026-04-01", "2026-04-01")
    dataset = parse_sources(exported, period=period)
    assert dataset.labels[0].printed_at is None
    assert len(dataset.labels) == len(dataset.cash_prices) == len(dataset.complaints) == 1
    assert dataset.complaints[0].text == "current"
    assert ("S", "P") not in dataset.blocked_positions
    assert ("S", "Q") in dataset.blocked_positions
    assert {
        (issue.source, issue.row_number, issue.field, issue.message)
        for issue in dataset.issues
        if issue.code == "outside_observation_period"
    } == {
        ("labels", 2, "printed_at", "Date outside the observation period"),
        ("labels", 3, "changed_at", "Date outside the observation period"),
        ("cash_prices", 3, "active_from", "Date outside the observation period"),
        ("complaints", 2, "complaint_time", "Date outside the observation period"),
    }
    assert any(
        issue.source == "labels" and issue.field == "changed_at" and issue.code == "invalid_value"
        for issue in dataset.issues
    )
    assert not any(issue.code in {"duplicate", "conflict"} for issue in dataset.issues)
    assert not parse_sources(exported).complaints


def test_manifest_part_applies_same_filter_to_external_complaint_marks(tmp_path: Path):
    filename, payload = sources(complaints="C1,S,P,1900-01-01T09:00:00+03:00,old\n")["complaints"]
    path = tmp_path / filename
    path.write_bytes(payload)
    dataset = parse_part_files(
        {"complaints": path},
        part_id="part",
        complaint_marks={2: "conflict"},
        period=make_period("2026-04-01", "2026-04-01"),
    )
    [issue] = dataset.issues
    assert (issue.code, issue.field, issue.part_id) == (
        "outside_observation_period",
        "complaint_time",
        "part",
    )


def test_guard_counts_early_dated_invalid_row_and_late_print():
    exported = sources(
        labels=(
            "S,P,10,regular,2026-04-01T00:00:00+03:00,2026-04-02T00:00:00+03:00,L\n"
            "S,P,bad,regular,1900-01-01T00:00:00+03:00,,L\n"
        )
    )
    with pytest.raises(ValueError, match="366"):
        validate_observations(parse_sources(exported), MOSCOW.key, as_of=None, period=None)

    tomorrow = datetime.now(MOSCOW).date() + timedelta(days=1)
    future_print = sources(
        labels=f"S,P,10,regular,2026-04-01T00:00:00+03:00,{tomorrow}T00:00:00+03:00,L\n",
    )
    with pytest.raises(ValueError):
        validate_observations(parse_sources(future_print), MOSCOW.key, as_of=None, period=None)


def test_guard_rejects_as_of_outside_selected_period_and_future_as_of():
    period = make_period("2026-04-01", "2026-04-02")
    dataset = parse_sources(sources())
    with pytest.raises(ValueError):
        validate_observations(
            dataset,
            MOSCOW.key,
            as_of=datetime(2026, 4, 3, tzinfo=MOSCOW),
            period=period,
        )
    validate_observations(dataset, MOSCOW.key, as_of=period.cutoff(MOSCOW), period=period)
    tomorrow = datetime.now(MOSCOW) + timedelta(days=1)
    with pytest.raises(ValueError):
        validate_observations(dataset, MOSCOW.key, as_of=tomorrow, period=None)
    with pytest.raises(ValueError, match="конец периода"):
        validate_observations(
            dataset,
            MOSCOW.key,
            as_of=period.cutoff(MOSCOW),
            period=make_period(period.start, tomorrow.date()),
        )


def test_guard_accepts_366_inclusive_calendar_days_or_a_longer_explicit_period():
    first = "2024-01-01"
    last = "2024-12-31"
    labels = f"S,P,10,regular,{first},,L\nS,P,11,regular,{last},,L\n"
    dataset = parse_sources(sources(labels=labels))
    validate_observations(dataset, MOSCOW.key, as_of=None, period=None)
    later = parse_sources(sources(labels=labels + "S,P,12,regular,2025-01-01,,L\n"))
    with pytest.raises(ValueError, match="366"):
        validate_observations(later, MOSCOW.key, as_of=None, period=None)
    validate_observations(later, MOSCOW.key, as_of=None, period=make_period(first, "2025-01-01"))
