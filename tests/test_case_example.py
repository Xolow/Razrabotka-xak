"""Small independent checks of timeline, map and comparison behavior."""

from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal

from price_control.analysis import analyze
from price_control.features import build_timeline, heatmap, position_kind, visible_group
from price_control.inputs import parse_sources

MOSCOW = "Europe/Moscow"
EVENING = datetime.fromisoformat("2026-01-06T20:00:00+03:00")
MORNING = datetime.fromisoformat("2026-01-07T10:00:00+03:00")
PAIR = ("S1", "P1")


def current(result):
    return {
        (finding.store_id, finding.product_id): finding
        for finding in result.findings
        if finding.ended_at is None
    }


def test_prices_print_and_daily_map(pricing_sources):
    dataset = parse_sources(pricing_sources, MOSCOW)
    evening = analyze(dataset, as_of=EVENING)
    morning = analyze(dataset, as_of=MORNING)
    delayed = current(evening)[PAIR]
    printed = current(morning)[PAIR]
    for finding in (delayed, printed):
        assert finding.cash_price - finding.label_price == Decimal("6.25")
        assert "price_difference" in finding.reason_codes
    assert delayed.printed_at is None
    assert "print_pending" in delayed.reason_codes
    assert delayed.complaint_ids == ("C1",)
    assert printed.printed_at == morning.as_of
    assert "print_late" in printed.reason_codes

    aligned = current(evening)[("S2", "P1")]
    assert aligned.cash_price == aligned.label_price
    assert aligned.reason_codes == ("print_late",)

    timeline = tuple(
        [asdict(row) for row in rows if (row.store_id, row.product_id) == PAIR]
        for rows in (dataset.labels, dataset.cash_prices, dataset.complaints)
    )
    print_delay = timedelta(minutes=120)
    hidden = build_timeline(*timeline, as_of=evening.as_of, print_delay=print_delay)
    assert "printed" not in {item["kind"] for item in hidden}
    assert "complaint" in {item["kind"] for item in hidden}
    shown = build_timeline(*timeline, as_of=morning.as_of, print_delay=print_delay)
    assert "printed" in {item["kind"] for item in shown}

    moments = {}
    for rows, field in (
        (dataset.labels, "changed_at"),
        (dataset.cash_prices, "active_from"),
        (dataset.complaints, "complaint_time"),
    ):
        for row in rows:
            moments.setdefault(row.store_id, []).append(getattr(row, field))
    board = heatmap(morning.findings, moments, timezone=MOSCOW, as_of=morning.as_of)
    assert board["days"][0] == "2026-01-06"
    assert {row["store_id"]: row["cells"][0]["count"] for row in board["rows"]} == {
        "S1": 1,
        "S2": 0,
    }


def test_aligned_prices_are_not_a_missing_cash_price(pricing_sources):
    filename, payload = pricing_sources["cash_prices"]
    previous = current(analyze(parse_sources(pricing_sources, MOSCOW), as_of=MORNING))[PAIR]
    remaining = [row for row in payload.splitlines() if not row.startswith(b"S1,P1,")]
    variants = {
        "aligned": payload.replace(b"S1,P1,55.75,", b"S1,P1,49.50,"),
        "insufficient": b"\n".join(remaining) + b"\n",
    }
    prior_kind = position_kind(previous.label_price, previous.cash_price, previous.reason_codes)
    assert prior_kind == "discrepancy"
    for expected, variant in variants.items():
        sources = pricing_sources | {"cash_prices": (filename, variant)}
        after = current(analyze(parse_sources(sources, MOSCOW), as_of=MORNING))[PAIR]
        kind = position_kind(after.label_price, after.cash_price, after.reason_codes)
        assert visible_group(prior_kind, kind) == expected
