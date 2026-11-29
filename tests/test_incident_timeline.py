"""Store map of one incident group: membership, order and stable axis."""

from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from price_control.analysis import analyze
from price_control.inputs import parse_sources
from price_control.rules import compose_incident_timeline, group_incidents, window_bounds
from scripts.generate_data import generate_rows, generate_sources

MOSCOW = ZoneInfo("Europe/Moscow")


def _check(**kwargs):
    base = {
        "id": uuid4(),
        "store_id": "S001",
        "product_id": "P0150",
        "risk": "high",
        "label_price": Decimal("100.00"),
        "cash_price": Decimal("120.00"),
        "label_type": "regular",
        "complaint_ids": [],
        "reason_codes": ["price_difference"],
        "status": "open",
        "ended_at": None,
        "started_at": datetime(2026, 1, 11, 12, 5, tzinfo=MOSCOW),
        "recommendation": "Проверить",
        "evidence": {},
        "cash_source": "PL-WAVE",
        "cash_active_from": datetime(2026, 1, 11, 12, 5, tzinfo=MOSCOW),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


def _event(check, status, when):
    return SimpleNamespace(check_id=check.id, new_status=status, occurred_at=when, previous_status="open")


def _wave():
    start, end = window_bounds(datetime(2026, 1, 11, 15, tzinfo=MOSCOW), 60)
    checks = []
    for index in range(5):
        moment = start + timedelta(minutes=5 + 8 * index)
        checks.append(
            _check(
                store_id=f"S{index + 1:03}",
                started_at=moment,
                cash_active_from=moment,
            )
        )
    return start, end, checks


def _compose(checks, events=(), **kwargs):
    start, _end, _checks = _wave()
    params = {
        "price_list": "PL-WAVE",
        "direction": "cash_higher",
        "window_start": start,
        "period_start": None,
        "period_end": None,
        "offset": 0,
        "limit": 50,
    }
    params.update(kwargs)
    return compose_incident_timeline(checks, events, **params)


def test_repeat_episodes_other_list_sign_and_boundary_stay_apart():
    start, end, checks = _wave()
    repeat = _check(
        store_id="S001",
        product_id="P0150",
        started_at=start + timedelta(minutes=30),
        cash_active_from=start + timedelta(minutes=5),
        status="confirmed",
    )
    checks.append(repeat)
    checks.append(
        _check(
            store_id="S009",
            product_id="P9000",
            cash_source="PL-OTHER",
            cash_active_from=start + timedelta(minutes=6),
            started_at=start + timedelta(minutes=6),
        )
    )
    checks.append(
        _check(
            store_id="S008",
            label_price=Decimal("130.00"),
            cash_price=Decimal("120.00"),
            cash_active_from=start + timedelta(minutes=7),
            started_at=start + timedelta(minutes=7),
        )
    )
    checks.append(
        _check(
            store_id="S007",
            product_id="P0151",
            cash_active_from=end,
            started_at=end,
        )
    )
    confirmed_at = datetime(2026, 1, 12, 9, tzinfo=MOSCOW)
    resolved_at = datetime(2026, 1, 12, 11, tzinfo=MOSCOW)
    dismissed = _check(
        store_id="S002",
        product_id="P0152",
        status="dismissed",
        started_at=start + timedelta(minutes=14),
        cash_active_from=start + timedelta(minutes=13),
    )
    checks.append(dismissed)
    body = _compose(
        checks,
        [
            _event(repeat, "confirmed", confirmed_at),
            _event(repeat, "resolved", resolved_at),
            _event(dismissed, "dismissed", confirmed_at),
        ],
    )
    assert body is not None
    assert [row["store_id"] for row in body["items"]] == ["S001", "S002", "S003", "S004", "S005"]
    first = body["items"][0]
    assert first["episodes"] == 2
    assert first["positions"] == 1
    assert first["first_confirmed_at"] == confirmed_at.astimezone(first["first_confirmed_at"].tzinfo)
    assert first["first_resolved_at"] == resolved_at.astimezone(first["first_resolved_at"].tzinfo)
    assert first["status_counts"] == {"open": 1, "confirmed": 1, "resolved": 0, "dismissed": 0}
    second = body["items"][1]
    assert second["first_confirmed_at"] is None
    assert second["first_resolved_at"] is None
    assert second["status_counts"]["dismissed"] == 1
    assert body["window_start"] == start.astimezone(body["window_start"].tzinfo)
    assert body["window_end"] == end.astimezone(body["window_end"].tzinfo)
    assert "S007" not in {row["store_id"] for row in body["items"]}
    assert "S008" not in {row["store_id"] for row in body["items"]}
    assert "S009" not in {row["store_id"] for row in body["items"]}


def test_pages_keep_axis_total_and_order():
    _start, _end, checks = _wave()
    same = {key: [] for key in ("window_start", "window_end", "axis_start", "axis_end", "total")}
    seen = []
    for offset in (0, 2, 4, 6):
        page = _compose(checks, offset=offset, limit=2)
        assert page is not None
        if not same["total"]:
            same = {key: page[key] for key in same}
        else:
            assert {key: page[key] for key in same} == same
        seen.extend(row["store_id"] for row in page["items"])
    assert same["total"] == 5
    assert seen == ["S001", "S002", "S003", "S004", "S005"]
    tail = _compose(checks, offset=4, limit=2)
    assert [row["store_id"] for row in tail["items"]] == ["S005"]
    empty = _compose(checks, offset=5, limit=2)
    assert empty["items"] == []
    assert empty["total"] == 5
    assert empty["axis_start"] == same["axis_start"]
    assert empty["axis_end"] == same["axis_end"]


def test_tie_uses_product_then_identifier_and_small_group_is_absent():
    start, _end, checks = _wave()
    moment = start + timedelta(minutes=5)
    low = UUID(int=1)
    high = UUID(int=2)
    checks[0] = _check(id=high, store_id="S001", product_id="P0200", started_at=moment, cash_active_from=moment)
    earlier_product = _check(
        id=low,
        store_id="S001",
        product_id="P0100",
        started_at=moment,
        cash_active_from=moment,
    )
    checks.append(earlier_product)
    body = _compose(checks)
    assert body["items"][0]["check_id"] == low
    assert compose_incident_timeline(
        checks[:2],
        [],
        price_list="PL-WAVE",
        direction="cash_higher",
        window_start=start,
        period_start=None,
        period_end=None,
        offset=0,
        limit=50,
    ) is None


def test_demo_wave_has_five_stores_and_catalog_size():
    rows = generate_rows()
    stores = {row[0] for row in rows["labels"]}
    products = {row[1] for row in rows["labels"] if str(row[1]).startswith("P")}
    assert stores == {f"S{index:03}" for index in range(1, 6)}
    assert len(products) == 150
    dataset = parse_sources(generate_sources(), "Europe/Moscow")
    result = analyze(dataset, print_delay_minutes=120)
    checks = []
    for index, finding in enumerate(result.findings, start=1):
        checks.append(
            SimpleNamespace(
                id=UUID(int=index),
                status="open",
                evidence={},
                store_id=finding.store_id,
                product_id=finding.product_id,
                reason_codes=list(finding.reason_codes),
                label_price=finding.label_price,
                cash_price=finding.cash_price,
                cash_source=finding.cash_source,
                cash_active_from=finding.cash_active_from,
                started_at=finding.started_at,
                ended_at=finding.ended_at,
            )
        )
    period_start = datetime(2026, 1, 11, tzinfo=MOSCOW)
    period_end = datetime(2026, 1, 12, tzinfo=MOSCOW)
    grouped = group_incidents(
        checks,
        period_start=period_start,
        period_end=period_end,
    )
    wave = next(group for group in grouped["groups"] if group["price_list"] == "PL-WAVE")
    assert wave["stores"] == 5
    first = compose_incident_timeline(
        checks,
        [],
        price_list=wave["price_list"],
        direction=wave["direction"],
        window_start=wave["window_start"],
        period_start=period_start,
        period_end=period_end,
        offset=0,
        limit=2,
    )
    second = compose_incident_timeline(
        checks,
        [],
        price_list=wave["price_list"],
        direction=wave["direction"],
        window_start=wave["window_start"],
        period_start=period_start,
        period_end=period_end,
        offset=2,
        limit=2,
    )
    assert first["total"] == second["total"] == 5
    assert first["axis_start"] == second["axis_start"]
    assert first["axis_end"] == second["axis_end"]
    assert first["window_start"] == second["window_start"]
    assert [row["store_id"] for row in first["items"]] == ["S001", "S002"]
    assert {row["positions"] for row in first["items"] + second["items"]} == {1}
    assert all(row["episodes"] >= 1 for row in first["items"])
