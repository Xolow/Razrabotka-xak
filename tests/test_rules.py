"""Incident groups, shift plans, data quality and the small generator profiles."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from price_control.analysis import analyze
from price_control.inputs import parse_sources
from price_control.rules import group_incidents, quality_snapshot, shift_plan, window_bounds
from scripts.generate_data import generate_sources

MOSCOW = ZoneInfo("Europe/Moscow")


def _check(**kwargs):
    base = {
        "id": uuid4(),
        "store_id": "S1",
        "product_id": "P",
        "risk": "high",
        "label_price": None,
        "cash_price": None,
        "label_type": "regular",
        "complaint_ids": [],
        "reason_codes": ["price_difference"],
        "status": "open",
        "ended_at": None,
        "started_at": datetime(2026, 4, 6, 9, tzinfo=MOSCOW),
        "recommendation": "Проверить",
        "evidence": {},
        "cash_source": "PL",
        "cash_active_from": datetime(2026, 4, 6, 9, tzinfo=MOSCOW),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_window_boundary_is_half_open():
    start, end = window_bounds(datetime(2026, 4, 6, 12, 10, tzinfo=MOSCOW), 60)
    assert window_bounds(start, 60)[0] == start
    assert window_bounds(end, 60)[0] == end
    assert window_bounds(end - timedelta(microseconds=1), 60)[0] == start


def test_incident_groups_five_stores_and_keeps_decoys_apart():
    start, _end = window_bounds(datetime(2026, 4, 15, 12, tzinfo=MOSCOW), 60)
    checks = []
    for index in range(5):
        checks.append(
            _check(
                store_id=f"S{index}",
                product_id="W",
                label_price=__import__("decimal").Decimal("100.00"),
                cash_price=__import__("decimal").Decimal("120.00"),
                cash_source="PL-WAVE",
                cash_active_from=start + timedelta(minutes=5 + index),
            )
        )
    checks.append(
        _check(
            store_id="S0",
            product_id="W",
            label_price=__import__("decimal").Decimal("110.00"),
            cash_price=__import__("decimal").Decimal("120.00"),
            cash_source="PL-WAVE",
            cash_active_from=start + timedelta(minutes=5),
            started_at=start + timedelta(minutes=20),
        )
    )
    checks.append(
        _check(
            store_id="OTHER",
            cash_source="PL-OTHER",
            label_price=__import__("decimal").Decimal("100"),
            cash_price=__import__("decimal").Decimal("120"),
            cash_active_from=start + timedelta(minutes=6),
        )
    )
    checks.append(
        _check(
            store_id="LOW",
            cash_source="PL-WAVE",
            label_price=__import__("decimal").Decimal("100"),
            cash_price=__import__("decimal").Decimal("80"),
            cash_active_from=start + timedelta(minutes=7),
        )
    )
    checks.append(
        _check(
            store_id="LATE",
            cash_source="PL-WAVE",
            label_price=__import__("decimal").Decimal("100"),
            cash_price=__import__("decimal").Decimal("120"),
            cash_active_from=start + timedelta(minutes=60),
        )
    )
    grouped = group_incidents(checks)
    assert grouped["availability"] == "ok"
    assert len(grouped["groups"]) == 1
    group = grouped["groups"][0]
    assert group["stores"] == 5
    assert group["positions"] == 5
    assert group["title"] == "Возможный массовый инцидент"
    assert "S0" in group["store_ids"] and "LATE" not in group["store_ids"]


def test_shift_plan_limits_unique_products_and_refills():
    from decimal import Decimal

    checks = []
    for index in range(12):
        checks.append(
            _check(
                store_id="PLAN",
                product_id=f"A{index:02d}",
                label_price=Decimal(100),
                cash_price=Decimal(180 - index),
                complaint_ids=["c"] if index == 0 else [],
            )
        )
    checks.append(
        _check(
            store_id="PLAN",
            product_id="A00",
            label_price=Decimal(105),
            cash_price=Decimal(180),
            started_at=datetime(2026, 4, 6, 11, tzinfo=MOSCOW),
        )
    )
    checks.append(_check(store_id="PLAN", product_id="CLOSED", status="resolved"))
    page, available, _reasons = shift_plan(checks, "PLAN", 10)
    assert available == 12
    assert len(page) == 10
    assert len({item.product_id for item in page}) == 10
    top = page[0].product_id
    for item in checks:
        if item.product_id == top:
            item.status = "resolved"
    refilled, still, _reasons = shift_plan(checks, "PLAN", 10)
    assert still == 11
    assert len(refilled) == 10
    assert top not in {item.product_id for item in refilled}
    assert page[1].product_id == refilled[0].product_id


def test_demo_profile_covers_incident_plan_and_quality():
    sources = generate_sources(42)
    dataset = parse_sources(sources)
    text = sources["complaints"][1].decode("utf-8")
    assert '«цена не та»' in text and '"кавычки"' in text and "\nВторая строка." in text
    result = analyze(dataset, print_delay_minutes=120)
    checks = []
    for finding in result.findings:
        checks.append(
            SimpleNamespace(
                id=uuid4(),
                store_id=finding.store_id,
                product_id=finding.product_id,
                risk=finding.risk,
                label_price=finding.label_price,
                cash_price=finding.cash_price,
                complaint_ids=list(finding.complaint_ids),
                reason_codes=list(finding.reason_codes),
                status="open",
                ended_at=finding.ended_at,
                started_at=finding.started_at,
                recommendation=finding.recommendation,
                evidence={
                    "cash_source": finding.cash_source,
                    "cash_active_from": finding.cash_active_from,
                },
                cash_source=finding.cash_source,
                cash_active_from=finding.cash_active_from,
            )
        )
    grouped = group_incidents(checks, store_id="I01")
    assert grouped["availability"] == "ok"
    assert grouped["groups"][0]["stores"] == 5
    assert "I06" not in grouped["groups"][0]["store_ids"]
    page, available, _reasons = shift_plan(checks, "PLAN", 10)
    assert available >= 12
    assert len({item.product_id for item in page}) == 10
    cells = quality_snapshot(
        dataset.labels,
        dataset.cash_prices,
        dataset.complaints,
        invalid_pairs=set(dataset.blocked_invalid),
        conflict_pairs=set(dataset.blocked_conflict),
        block_times=dataset.block_times,
        timezone="Europe/Moscow",
        as_of=result.as_of,
    )
    sparse = next(cell for cell in cells if cell["store_id"] == "Q1" and cell["day"] == "2026-01-06")
    assert sparse["observed"] == 4
    assert sparse["comparable"] == 1
    assert sparse["missing_price"] == 2
    assert sparse["conflict"] == 1
    assert sparse["invalid"] == 0
    assert sparse["discrepancies"] == 0
    assert sparse["coverage"] == 0.25
    assert sparse["comparable"] + sparse["missing_price"] + sparse["conflict"] + sparse["invalid"] == 4
    full = next(cell for cell in cells if cell["store_id"] == "Q2" and cell["day"] == "2026-01-06")
    assert full["comparable"] == full["observed"]
    assert full["discrepancies"] == 0
    assert not any(cell["store_id"] == "Q3" and cell["day"] == "2026-01-06" for cell in cells)
