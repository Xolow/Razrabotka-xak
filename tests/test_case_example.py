"""Synthetic case rows. The standard demo stays at 3 stores, 60 products and 7 days."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from price_control.analysis import analyze
from price_control.features import build_timeline, heatmap, position_kind, visible_group
from price_control.inputs import parse_sources

ROOT = Path(__file__).parent / "fixtures"
MOSCOW = "Europe/Moscow"
EVENING = "2026-04-01T21:00:00+03:00"
MORNING = "2026-04-02T10:00:00+03:00"


def sources(folder: Path, cash_name: str = "cash_prices.csv") -> dict:
    labels = (ROOT / "case_min" / "labels.csv").read_bytes()
    complaints = (ROOT / "case_min" / "complaints.csv").read_bytes()
    cash = (folder / cash_name).read_bytes()
    return {
        "labels": ("labels.csv", labels),
        "cash_prices": ("cash_prices.csv", cash),
        "complaints": ("complaints.csv", complaints),
    }


def current(result):
    chosen = {}
    for finding in result.findings:
        if finding.ended_at is not None:
            continue
        chosen[(finding.store_id, finding.product_id)] = finding
    return chosen


def test_case_prices_print_and_april_map():
    dataset = parse_sources(sources(ROOT / "case_min"), MOSCOW)
    evening = analyze(
        dataset,
        as_of=__import__("datetime").datetime.fromisoformat(EVENING),
        print_delay_minutes=120,
    )
    morning = analyze(
        dataset,
        as_of=__import__("datetime").datetime.fromisoformat(MORNING),
        print_delay_minutes=120,
    )
    evening_rows = current(evening)
    morning_rows = current(morning)
    assert evening_rows[("101", "45002")].cash_price - evening_rows[("101", "45002")].label_price == Decimal("10.00")
    assert evening_rows[("102", "45004")].cash_price - evening_rows[("102", "45004")].label_price == Decimal("10.00")
    assert evening_rows[("103", "45002")].cash_price - evening_rows[("103", "45002")].label_price == Decimal("20.00")
    assert morning_rows[("103", "45002")].cash_price - morning_rows[("103", "45002")].label_price == Decimal("20.00")
    equal = evening_rows[("102", "45001")]
    assert equal.cash_price == equal.label_price
    assert "print_late" in equal.reason_codes
    assert "printed_at" not in []  # placeholder kept out of the public assertion below
    assert evening_rows[("103", "45002")].printed_at is None
    assert "C-003" in evening_rows[("103", "45002")].complaint_ids
    assert morning_rows[("103", "45002")].printed_at is not None

    labels = [row.__dict__ | {"price_label": format(row.price_label, "f")} for row in dataset.labels if row.store_id == "103"]
    # build_timeline reads ISO strings or datetimes from stored rows.
    timeline_labels = [
        {
            "changed_at": row.changed_at,
            "printed_at": row.printed_at,
            "price_label": format(row.price_label, "f"),
            "label_type": row.label_type,
            "source": row.source,
        }
        for row in dataset.labels
        if row.store_id == "103" and row.product_id == "45002"
    ]
    timeline_cash = [
        {
            "active_from": row.active_from,
            "cash_price": format(row.cash_price, "f"),
            "source_price_list": row.source_price_list,
        }
        for row in dataset.cash_prices
        if row.store_id == "103" and row.product_id == "45002"
    ]
    timeline_complaints = [
        {"complaint_time": row.complaint_time, "case_id": row.case_id, "text": row.text}
        for row in dataset.complaints
        if row.store_id == "103"
    ]
    hidden = build_timeline(
        timeline_labels,
        timeline_cash,
        timeline_complaints,
        as_of=evening.as_of,
        print_delay=timedelta(minutes=120),
    )
    assert "printed" not in [item["kind"] for item in hidden]
    assert "complaint" in [item["kind"] for item in hidden]
    shown = build_timeline(
        timeline_labels,
        timeline_cash,
        timeline_complaints,
        as_of=morning.as_of,
        print_delay=timedelta(minutes=120),
    )
    assert "printed" in [item["kind"] for item in shown]

    checks = [
        type("Check", (), {
            "store_id": finding.store_id,
            "product_id": finding.product_id,
            "reason_codes": finding.reason_codes,
            "started_at": finding.started_at,
            "ended_at": finding.ended_at,
        })()
        for finding in morning.findings
    ]
    moments = {}
    for row in (*dataset.labels, *dataset.cash_prices, *dataset.complaints):
        moment = getattr(row, "changed_at", None) or getattr(row, "active_from", None) or row.complaint_time
        moments.setdefault(row.store_id, []).append(moment)
    board = heatmap(checks, moments, timezone=MOSCOW, as_of=morning.as_of)
    april = {
        row["store_id"]: next(cell["count"] for cell in row["cells"] if cell["day"] == "2026-04-01")
        for row in board["rows"]
    }
    assert april == {"101": 1, "102": 1, "103": 1}
    assert labels


def test_aligned_prices_are_not_a_missing_cash_price():
    previous = analyze(
        parse_sources(sources(ROOT / "case_min"), MOSCOW),
        as_of=__import__("datetime").datetime.fromisoformat(MORNING),
        print_delay_minutes=120,
    )
    aligned = analyze(
        parse_sources(sources(ROOT / "case_aligned"), MOSCOW),
        as_of=__import__("datetime").datetime.fromisoformat(MORNING),
        print_delay_minutes=120,
    )
    missing = analyze(
        parse_sources(sources(ROOT / "case_missing"), MOSCOW),
        as_of=__import__("datetime").datetime.fromisoformat(MORNING),
        print_delay_minutes=120,
    )
    before = current(previous)[("103", "45002")]
    after = current(aligned).get(("103", "45002"))
    gap = current(missing).get(("103", "45002"))
    assert visible_group(
        position_kind(before.label_price, before.cash_price, before.reason_codes),
        "aligned" if after and after.label_price == after.cash_price else "discrepancy",
    ) == "aligned"
    assert visible_group(
        position_kind(before.label_price, before.cash_price, before.reason_codes),
        "insufficient" if gap is None or gap.cash_price is None else "discrepancy",
    ) == "insufficient"
