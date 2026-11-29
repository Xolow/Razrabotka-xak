"""Verify the supplied sources when they are present outside Git."""

import csv
import io
import os
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from price_control.analysis import analyze
from price_control.inputs import HEADERS, parse_sources
from price_control.participant_data import participant_data_dir, read_participant_sources
from price_control.service import calculate

MOSCOW = ZoneInfo("Europe/Moscow")
PARTICIPANT_FILES = {
    "labels": ("price_labels.csv", 97_444, "changed_at"),
    "cash_prices": ("cash_prices.csv", 95_961, "active_from"),
    "complaints": ("complaints.csv", 24_643, "complaint_time"),
}


@pytest.fixture(scope="module")
def participant_sources():
    directory = participant_data_dir()
    if not os.getenv("PRICING_PARTICIPANT_DATA_DIR") and not any(
        (directory / filename).exists() for filename, _, _ in PARTICIPANT_FILES.values()
    ):
        pytest.skip("Participant CSV files are absent from data/participants")
    return read_participant_sources(directory)


@pytest.fixture(scope="module")
def participant_dataset(participant_sources):
    return parse_sources(participant_sources, MOSCOW.key)


def test_supplied_csv_headers_row_counts_and_dates(participant_sources):
    assert set(participant_sources) == set(PARTICIPANT_FILES)
    for kind, (expected_filename, expected_count, time_field) in PARTICIPANT_FILES.items():
        filename, payload = participant_sources[kind]
        assert filename == expected_filename
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
        assert tuple(reader.fieldnames) == HEADERS[kind]
        dates = Counter(row[time_field] for row in reader)
        assert dates.total() == expected_count
        assert dates["1900-01-01 00:00"] > 0
        assert dates["2099-12-31 23:59"] > 0


def test_supplied_data_parses_with_reproducible_quality_counts(participant_dataset):
    accepted = {"labels": 57_769, "cash_prices": 57_569, "complaints": 14_069}
    assert {kind: len(getattr(participant_dataset, kind)) for kind in HEADERS} == accepted
    issues = Counter((issue.source, issue.code) for issue in participant_dataset.issues)
    assert issues == {
        ("labels", "invalid_value"): 52_734,
        ("labels", "conflict"): 4_596,
        ("labels", "duplicate"): 346,
        ("cash_prices", "invalid_value"): 39_240,
        ("cash_prices", "conflict"): 3_857,
        ("cash_prices", "duplicate"): 490,
        ("complaints", "invalid_value"): 6_381,
        ("complaints", "conflict"): 1_978,
        ("complaints", "duplicate"): 871,
    }
    assert any(
        issue.source == "labels" and issue.field == "printed_at"
        for issue in participant_dataset.issues
    )
    for kind, (_, _, field) in PARTICIPANT_FILES.items():
        dates = {
            getattr(row, field).astimezone(MOSCOW).date()
            for row in getattr(participant_dataset, kind)
        }
        assert {date(1900, 1, 1), date(2026, 4, 1), date(2026, 4, 21), date(2099, 12, 31)} <= dates


def test_supplied_prices_change_when_the_cash_version_becomes_active(participant_dataset):
    cutoff = datetime(2026, 4, 1, 10, tzinfo=MOSCOW)
    pair = ("101", "00045036")

    def current(as_of):
        result = analyze(participant_dataset, as_of=as_of)
        [finding] = [
            finding
            for finding in result.findings
            if (finding.store_id, finding.product_id) == pair and finding.ended_at is None
        ]
        return finding

    before = current(cutoff - timedelta(microseconds=1))
    assert before.reason_codes == ("cash_price_missing",)
    assert before.label_price == Decimal("1723.99")
    assert before.cash_price is None

    after = current(cutoff)
    assert after.reason_codes == ("price_difference",)
    assert after.cash_price == Decimal("1733.99")
    assert after.cash_price - after.label_price == Decimal("10.00")
    assert after.risk == "high"
    assert after.started_at == after.cash_active_from == cutoff


def test_supplied_data_calculation_uses_the_case_observation_period(participant_sources):
    dataset, result = calculate(participant_sources, MOSCOW.key, None, 120)
    assert result.as_of.astimezone(MOSCOW) == datetime(
        2026, 4, 21, 23, 59, 59, 999999, tzinfo=MOSCOW
    )
    assert len(result.findings) == 12_763
    assert Counter(
        issue.field for issue in dataset.issues if issue.code == "outside_observation_period"
    ) == {
        "changed_at": 3469,
        "active_from": 3540,
        "printed_at": 3427,
        "complaint_time": 540,
    }
    for kind, (_, _, field) in PARTICIPANT_FILES.items():
        days = {getattr(row, field).astimezone(MOSCOW).date() for row in getattr(dataset, kind)}
        assert min(days) == date(2026, 4, 1)
        assert max(days) == date(2026, 4, 21)
