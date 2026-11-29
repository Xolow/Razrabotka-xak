from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from price_control.features import (
    build_timeline,
    comparison_group,
    heatmap,
    overlaps_day,
    position_kind,
    select_priority,
    visible_group,
)

MOSCOW = timezone(timedelta(hours=3))


def moment(day, hour, minute=0):
    return datetime(2026, 4, day, hour, minute, tzinfo=MOSCOW)


def test_case_timeline_hides_later_print_and_shows_deadline():
    labels = [
        {
            "changed_at": moment(1, 9).isoformat(),
            "printed_at": moment(2, 10).isoformat(),
            "price_label": "119.99",
            "label_type": "regular",
            "source": "журнал",
        }
    ]
    cash = [
        {
            "active_from": moment(1, 9).isoformat(),
            "cash_price": "139.99",
            "source_price_list": "PL",
        }
    ]
    complaints = [
        {"complaint_time": moment(1, 19, 20).isoformat(), "case_id": "A-1", "text": "Дороже на кассе"}
    ]
    evening = build_timeline(
        labels, cash, complaints, as_of=moment(1, 21), print_delay=timedelta(hours=2)
    )
    kinds = [event["kind"] for event in evening]
    assert "printed" not in kinds
    assert "complaint" in kinds
    assert "print_deadline" in kinds
    assert "print_missing" in kinds
    label = next(event for event in evening if event["kind"] == "label_change")
    assert "Цена по данным о ценнике 119,99 ₽" in label["detail"]
    assert Decimal("139.99") - Decimal("119.99") == Decimal("20.00")

    morning = build_timeline(
        labels, cash, complaints, as_of=moment(2, 11), print_delay=timedelta(hours=2)
    )
    morning_kinds = [event["kind"] for event in morning]
    assert "printed" in morning_kinds
    assert "print_missing" not in morning_kinds
    assert all(event["occurred_at"] <= moment(2, 11).astimezone(UTC) for event in morning)


def test_equal_prices_align_and_a_missing_price_does_not():
    assert position_kind(Decimal(10), Decimal(10), ()) == "aligned"
    assert position_kind(Decimal(10), None, ("cash_price_missing",)) == "insufficient"
    assert position_kind(None, Decimal(10), ()) == "insufficient"
    assert comparison_group("discrepancy", "aligned") == "aligned"
    assert comparison_group("aligned", "discrepancy") == "appeared"
    assert comparison_group("discrepancy", "discrepancy") == "repeating"
    assert comparison_group("insufficient", "discrepancy") == "insufficient"
    assert visible_group("discrepancy", "aligned") == "aligned"
    assert visible_group("aligned", "aligned") is None
    assert visible_group("discrepancy", "insufficient") == "insufficient"


def test_heatmap_counts_a_product_once_and_marks_days_without_data():
    start = moment(1, 9).astimezone(UTC)
    later = moment(1, 18).astimezone(UTC)
    checks = [
        SimpleNamespace(
            store_id="103",
            product_id="45002",
            reason_codes=["price_difference"],
            started_at=start,
            ended_at=later,
        ),
        SimpleNamespace(
            store_id="103",
            product_id="45002",
            reason_codes=["price_difference"],
            started_at=later,
            ended_at=None,
        ),
    ]
    sources = {"103": [start]}
    result = heatmap(checks, sources, timezone="Europe/Moscow", as_of=moment(2, 12))
    first = result["rows"][0]["cells"][0]
    second = result["rows"][0]["cells"][1]
    assert first == {"day": "2026-04-01", "count": 1}
    assert second["count"] == 1
    assert overlaps_day(checks[1], datetime(2026, 4, 2).date(), "Europe/Moscow", moment(2, 12))


def test_priority_prefers_risk_then_higher_cash_then_complaint():
    def check(**kwargs):
        base = {
            "id": uuid4(),
            "store_id": "103",
            "product_id": "1",
            "risk": "low",
            "label_price": Decimal(10),
            "cash_price": Decimal(10),
            "complaint_ids": [],
            "status": "open",
            "ended_at": None,
            "started_at": moment(1, 9),
        }
        base.update(kwargs)
        return SimpleNamespace(**base)

    chosen = select_priority(
        [
            check(product_id="low"),
            check(product_id="gap", risk="high", cash_price=Decimal(30)),
            check(product_id="complaint", risk="high", complaint_ids=["c1"]),
            check(product_id="plain", risk="high"),
            check(product_id="closed", risk="high", status="resolved", cash_price=Decimal(99)),
        ],
        "103",
    )
    assert [item.product_id for item in chosen[:3]] == ["gap", "complaint", "plain"]
    assert "closed" not in [item.product_id for item in chosen]
