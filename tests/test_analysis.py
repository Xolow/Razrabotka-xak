from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from price_control.analysis import analyze
from price_control.inputs import CashRow, ComplaintRow, Dataset, LabelRow

ORIGIN = datetime(2026, 11, 29, 8, tzinfo=UTC)
POSITION = ("store-1", "sku-1")


def time(minute):
    return ORIGIN + timedelta(minutes=minute)


def label(price="10.00", *, changed=0, printed=0, kind="regular", row=2):
    return LabelRow(
        *POSITION,
        Decimal(price),
        kind,
        time(changed),
        time(printed) if printed is not None else None,
        "labels-log",
        row,
    )


def cash(price="10.00", *, active=0, row=2):
    return CashRow(*POSITION, Decimal(price), time(active), "price-list", row)


def complaint(case, at):
    return ComplaintRow(case, *POSITION, time(at), "Разная цена на товар", at + 2)


def test_as_of_never_applies_future_label_cash_or_complaint():
    dataset = Dataset(
        labels=[label(changed=10, printed=10)],
        cash_prices=[cash("10.01"), cash(active=20, row=3)],
        complaints=[complaint("after-cutoff", 21)],
    )

    result = analyze(dataset, as_of=time(15))

    incomplete, mismatch = result.findings
    assert (incomplete.started_at, incomplete.ended_at) == (time(0), time(10))
    assert incomplete.reason_codes == ("label_missing",)
    assert incomplete.label_price is None
    assert (mismatch.started_at, mismatch.ended_at) == (time(10), None)
    assert mismatch.reason_codes == ("price_difference",)
    assert mismatch.label_price == Decimal("10.00")
    assert mismatch.cash_price == Decimal("10.01")
    assert mismatch.risk == "high"
    assert mismatch.complaint_ids == ()


def test_boundary_updates_both_sources_before_linking_complaint():
    dataset = Dataset(
        labels=[label(), label("11.50", changed=20, printed=20, row=3)],
        cash_prices=[cash("10.50"), cash("11.50", active=20, row=3)],
        complaints=[complaint("last-mismatch", 19), complaint("already-aligned", 20)],
    )

    result = analyze(dataset)

    mismatch, complaint_only = result.findings
    assert result.as_of == time(20)
    assert mismatch.ended_at == time(20)
    assert mismatch.complaint_ids == ("last-mismatch",)
    assert complaint_only.started_at == time(20)
    assert (complaint_only.label_row, complaint_only.cash_row) == (3, 3)
    assert complaint_only.complaint_ids == ("already-aligned",)
    assert complaint_only.reason_codes == ("complaint", "repeated_complaints")


def test_print_deadline_and_late_print_have_distinct_evidence():
    dataset = Dataset(labels=[label(printed=35)], cash_prices=[cash()])

    assert analyze(dataset, as_of=time(29), print_delay_minutes=30).findings == []
    pending = analyze(dataset, as_of=time(30), print_delay_minutes=30).findings[0]
    assert pending.reason_codes == ("print_pending",)
    assert pending.printed_at is None
    assert pending.started_at == time(30)
    assert pending.ended_at is None
    assert pending.risk == "low"

    result = analyze(dataset, print_delay_minutes=30)
    pending, recorded_late = result.findings
    assert pending.ended_at == time(35)
    assert recorded_late.reason_codes == ("print_late",)
    assert recorded_late.started_at == recorded_late.printed_at == time(35)
    assert "полке" in recorded_late.recommendation


def test_print_at_deadline_is_on_time_and_superseded_timer_is_ignored():
    dataset = Dataset(
        labels=[label(printed=None), label(changed=5, printed=35, row=3)],
        cash_prices=[cash()],
    )

    assert analyze(dataset, as_of=time(75), print_delay_minutes=30).findings == []


def test_invalid_print_timestamp_leaves_nominal_prices_comparable():
    dataset = Dataset(labels=[label(printed=-10)], cash_prices=[cash("10.01")])

    result = analyze(dataset)

    assert result.as_of == time(0)
    finding = result.findings[0]
    assert finding.reason_codes == ("price_difference", "print_time_invalid")
    assert finding.printed_at is None
    assert finding.risk == "high"


def test_blocked_source_never_exposes_nominal_prices_or_promo_comparisons():
    dataset = Dataset(
        labels=[label(kind="promo")],
        cash_prices=[cash("11.00"), cash("12.00", active=10, row=3)],
        complaints=[complaint("source-check", 11)],
        blocked_positions={POSITION},
    )

    result = analyze(dataset)

    assert not result.promo_positions and not result.promo_mismatches
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.reason_codes == ("source_conflict", "complaint")
    assert finding.label_price is finding.cash_price is None
    assert finding.complaint_ids == ("source-check",)


def test_promo_kpi_compares_unique_pairs_across_observed_versions():
    dataset = Dataset(
        labels=[label("12.00", kind="ПРОМО"), label("10.00", changed=25, printed=25, row=3)],
        cash_prices=[cash(), cash("9.00", active=10, row=3), cash(active=25, row=4)],
    )

    result = analyze(dataset)

    assert result.promo_positions == result.promo_mismatches == {POSITION}
    assert len(result.findings) == 2
    assert all(finding.risk == "high" for finding in result.findings)
    assert result.findings[-1].ended_at == time(25)


def test_repeated_complaints_aggregate_in_one_unchanged_episode():
    dataset = Dataset(
        labels=[label()],
        cash_prices=[cash()],
        complaints=[complaint("second", 8), complaint("first", 5)],
    )

    result = analyze(dataset)

    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.started_at == time(5)
    assert finding.complaint_ids == ("first", "second")
    assert finding.reason_codes == ("complaint", "repeated_complaints")
    assert finding.risk == "high"


def test_complaint_before_both_prices_is_not_linked_to_future_mismatch():
    dataset = Dataset(
        labels=[label(changed=15, printed=15)],
        cash_prices=[cash("12.00", active=15)],
        complaints=[complaint("prehistory", 5)],
    )

    unknown, mismatch = analyze(dataset).findings

    assert unknown.reason_codes == ("label_missing", "cash_price_missing", "complaint")
    assert unknown.ended_at == mismatch.started_at == time(15)
    assert unknown.complaint_ids == ("prehistory",)
    assert mismatch.complaint_ids == ()


@pytest.mark.parametrize("delay", [-1, 0.5, True])
def test_print_delay_must_be_a_nonnegative_integer(delay):
    with pytest.raises(ValueError):
        analyze(Dataset(), print_delay_minutes=delay)


def test_cutoff_requires_timezone_and_normalizes_to_utc():
    with pytest.raises(ValueError):
        analyze(Dataset(), as_of=ORIGIN.replace(tzinfo=None))
    assert analyze(Dataset(), as_of=ORIGIN).as_of == ORIGIN
