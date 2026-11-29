"""Incident groups, shift plans and data-quality cells.

These rules read already stored checks and source rows. They do not create
inspections and they do not change prices.
"""

from __future__ import annotations

import base64
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .features import (
    _bounds,
    decimal,
    parse_time,
    position_kind,
    priority_key,
    priority_reasons,
    reporting_days,
)
from .inputs import PriceBlockEvent

DEFAULT_WINDOW_MINUTES = 60
DEFAULT_MIN_STORES = 3
# Buckets are aligned to the Unix epoch in UTC.
# The start instant belongs to the bucket. The end instant belongs to the next one.
WINDOW_BOUNDARY = "half_open_unix"
PRIMARY_ORDER = ("invalid", "conflict", "missing_price")

INCIDENT_RULE = (
    "Группа собирается по прайс-листу, знаку разницы «касса минус цена по данным о ценнике» "
    f"и окну {DEFAULT_WINDOW_MINUTES} минут. Окно выровнено по эпохе Unix в UTC: "
    "левая граница входит в окно, правая относится к следующему. "
    f"В группу входят минимум {DEFAULT_MIN_STORES} разных магазина. "
    "Повторные эпизоды одной пары магазин–товар с той же кассовой версией считаются один раз. "
    "Подпись «Возможный массовый инцидент» — гипотеза, а не установленная причина."
)

SHIFT_RULE = (
    "План берёт уже созданные проверки со статусами «открыта» и «подтверждена», "
    "актуальные на срез. По каждой паре магазин–товар остаётся одна, самая приоритетная. "
    "Порядок: риск, касса дороже ценника, обращения, абсолютная разница, затем устойчивый ключ. "
    "Число — это число товарных позиций. Новые проверки при открытии плана не создаются."
)

QUALITY_RULE = (
    "Покрытие — пары с двумя действительными сопоставимыми ценами, делённые на наблюдаемые "
    "пары магазин–товар, у которых в срезе есть хотя бы один ценовой источник. "
    "Срез дня — конец местного дня, но не позже общего среза загрузки. "
    "Если признаков несколько, первичный выбирается в порядке: некорректные данные, "
    "конфликт версий, отсутствующая цена. Обращения рядом и в сумму покрытия не входят. "
    "Если календарный диапазон превышает 366 дней, показываются только даты наблюдений "
    "и дата среза."
)


def window_bounds(moment: datetime, window_minutes: int = DEFAULT_WINDOW_MINUTES):
    """Return the half-open UTC bucket [start, end) that contains moment."""
    if type(window_minutes) is not int or window_minutes <= 0:
        raise ValueError("window_minutes must be a positive integer")
    instant = moment if moment.utcoffset() is not None else moment.replace(tzinfo=UTC)
    instant = instant.astimezone(UTC)
    seconds = window_minutes * 60
    epoch = int(instant.timestamp())
    start_epoch = epoch - (epoch % seconds)
    start = datetime.fromtimestamp(start_epoch, UTC)
    return start, start + timedelta(seconds=seconds)


def incident_token(price_list: str, direction: str, start: datetime) -> str:
    raw = f"{price_list}\x1f{direction}\x1f{start.astimezone(UTC).isoformat()}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def parse_incident_token(token: str) -> tuple[str, str, datetime]:
    padded = token + ("=" * (-len(token) % 4))
    try:
        text = base64.urlsafe_b64decode(padded.encode()).decode()
        price_list, direction, raw_start = text.split("\x1f")
        start = datetime.fromisoformat(raw_start)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Неизвестная группа инцидента") from exc
    if start.utcoffset() is None:
        raise ValueError("Неизвестная группа инцидента")
    return price_list, direction, start.astimezone(UTC)


def _evidence(check) -> dict:
    evidence = getattr(check, "evidence", None) or {}
    return evidence if isinstance(evidence, dict) else {}


def _cash_source(check) -> str:
    column = getattr(check, "cash_source", None)
    if column:
        return str(column).strip()
    return str(_evidence(check).get("cash_source") or "").strip()


def _cash_moment(check) -> datetime | None:
    column = getattr(check, "cash_active_from", None)
    if column is not None:
        return parse_time(column)
    return parse_time(_evidence(check).get("cash_active_from"))


def _is_priced(check) -> bool:
    return "price_difference" in set(getattr(check, "reason_codes", None) or [])


def group_incidents(
    checks,
    *,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
    min_stores: int = DEFAULT_MIN_STORES,
    store_id: str | None = None,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
) -> dict:
    """Group priced checks that share a price list, direction and time bucket."""
    pairs: dict[tuple, set[tuple[str, str]]] = defaultdict(set)
    supporting: dict[tuple, list] = defaultdict(list)
    eligible = 0
    for check in checks:
        if not _is_priced(check) or "source_conflict" in set(check.reason_codes or []):
            continue
        label, cash = check.label_price, check.cash_price
        if label is None or cash is None or label == cash:
            continue
        source = _cash_source(check)
        moment = _cash_moment(check)
        if not source or moment is None:
            continue
        if period_start is not None and moment < period_start:
            continue
        if period_end is not None and moment >= period_end:
            continue
        eligible += 1
        direction = "cash_higher" if cash > label else "cash_lower"
        start, _end = window_bounds(moment, window_minutes)
        key = (source, direction, start)
        pairs[key].add((check.store_id, check.product_id))
        supporting[key].append(check)

    groups = []
    for (source, direction, start), pair_set in pairs.items():
        stores = {store for store, _product in pair_set}
        if store_id and store_id not in stores:
            continue
        if len(stores) < min_stores:
            continue
        end = start + timedelta(minutes=window_minutes)
        groups.append(
            {
                "id": incident_token(source, direction, start),
                "price_list": source,
                "direction": direction,
                "window_start": start,
                "window_end": end,
                "stores": len(stores),
                "store_ids": sorted(stores),
                "positions": len(pair_set),
                "episodes": len(supporting[(source, direction, start)]),
                "title": "Возможный массовый инцидент",
                "recommendation": (
                    "Сверить кассовую цену и ценники в магазинах группы. "
                    "Общий прайс-лист — гипотеза о связи, её подтверждает проверка."
                ),
            }
        )
    groups.sort(key=lambda item: (item["price_list"], item["direction"], item["window_start"], item["id"]))
    if eligible == 0:
        availability = "insufficient"
    elif not groups:
        availability = "empty"
    else:
        availability = "ok"
    return {
        "availability": availability,
        "window_minutes": window_minutes,
        "min_stores": min_stores,
        "boundary": WINDOW_BOUNDARY,
        "rule": INCIDENT_RULE,
        "eligible_episodes": eligible,
        "groups": groups,
    }


def _episode_in_group(
    check,
    *,
    price_list: str,
    direction: str,
    window_start: datetime,
    window_end: datetime,
    period_start: datetime | None,
    period_end: datetime | None,
) -> bool:
    """Same priced-episode rule as the incident list, narrowed to one group."""
    if not _is_priced(check) or "source_conflict" in set(check.reason_codes or []):
        return False
    label, cash = check.label_price, check.cash_price
    if label is None or cash is None or label == cash:
        return False
    source = _cash_source(check)
    moment = _cash_moment(check)
    if source != price_list or moment is None:
        return False
    if moment < window_start or moment >= window_end:
        return False
    way = "cash_higher" if cash > label else "cash_lower"
    if way != direction:
        return False
    if period_start is not None and moment < period_start:
        return False
    return period_end is None or moment < period_end


def compose_incident_timeline(
    checks,
    events,
    *,
    price_list: str,
    direction: str,
    window_start: datetime,
    period_start: datetime | None,
    period_end: datetime | None,
    offset: int,
    limit: int,
    min_stores: int = DEFAULT_MIN_STORES,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
) -> dict | None:
    """Aggregate one incident group by store before pagination.

    Returns None when the period does not contain a group of at least `min_stores`.
    An offset past the last store still returns the full store count and axis.
    """
    window_start = window_start.astimezone(UTC)
    window_end = window_start + timedelta(minutes=window_minutes)
    chosen = [
        check
        for check in checks
        if _episode_in_group(
            check,
            price_list=price_list,
            direction=direction,
            window_start=window_start,
            window_end=window_end,
            period_start=period_start,
            period_end=period_end,
        )
    ]
    by_store: dict[str, list] = defaultdict(list)
    for check in chosen:
        by_store[check.store_id].append(check)
    if len(by_store) < min_stores:
        return None
    by_check: dict = defaultdict(list)
    for event in events:
        by_check[event.check_id].append(event)
    rows = []
    for store_id, items in by_store.items():
        first = min(items, key=lambda item: (item.started_at, item.product_id, str(item.id)))
        counts = Counter(getattr(item, "status", None) or "open" for item in items)
        confirmed = []
        resolved = []
        for item in items:
            for event in by_check.get(item.id, []):
                if event.new_status == "confirmed":
                    confirmed.append(event.occurred_at)
                elif event.new_status == "resolved":
                    resolved.append(event.occurred_at)
        cash_moments = [moment for item in items if (moment := _cash_moment(item)) is not None]
        rows.append(
            {
                "store_id": store_id,
                "positions": len({item.product_id for item in items}),
                "episodes": len(items),
                "first_cash_active_from": min(cash_moments),
                "first_mismatch_at": min(item.started_at for item in items),
                "first_confirmed_at": min(confirmed) if confirmed else None,
                "first_resolved_at": min(resolved) if resolved else None,
                "status_counts": {
                    "open": counts["open"],
                    "confirmed": counts["confirmed"],
                    "resolved": counts["resolved"],
                    "dismissed": counts["dismissed"],
                },
                "check_id": first.id,
            }
        )
    rows.sort(key=lambda item: (item["first_mismatch_at"], item["store_id"]))
    mismatches = [item["first_mismatch_at"] for item in rows]
    return {
        "price_list": price_list,
        "direction": direction,
        "window_start": window_start,
        "window_end": window_end,
        "axis_start": min([window_start, *mismatches]),
        "axis_end": max([window_end, *mismatches]),
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": rows[offset : offset + limit],
    }


def shift_plan(checks, store_id: str, limit: int):
    """One current inspection per product, in the existing priority order."""
    if limit < 1:
        raise ValueError("limit must be positive")
    best = {}
    for check in checks:
        if check.store_id != store_id:
            continue
        if check.status not in ("open", "confirmed") or check.ended_at is not None:
            continue
        current = best.get(check.product_id)
        if current is None or priority_key(check) < priority_key(current):
            best[check.product_id] = check
    ordered = sorted(best.values(), key=priority_key)
    return ordered[:limit], len(ordered), [priority_reasons(check) for check in ordered[:limit]]


def _attr(row, name, default=None):
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def _as_decimal(value):
    return decimal(value)


def _quality_blocks(invalid_pairs, conflict_pairs, block_times, price_blocks):
    blocks = dict(price_blocks or {})
    for reason, pairs in (("invalid", invalid_pairs), ("conflict", conflict_pairs)):
        for pair in pairs:
            if price_blocks and pair in price_blocks:
                continue
            times = (block_times or {}).get(pair) or [None]
            blocks.setdefault(pair, []).extend(
                PriceBlockEvent(reason, parse_time(moment), "", 0) for moment in times
            )
    return blocks


def _index_prices(labels, cash_rows, complaints, price_blocks, cutoff_limit):
    grouped: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"labels": [], "cash": [], "complaints": []}
    )
    moments: list[datetime] = []
    for row in labels:
        moment = parse_time(_attr(row, "changed_at"))
        if moment is None or moment > cutoff_limit:
            continue
        key = (_attr(row, "store_id"), _attr(row, "product_id"))
        grouped[key]["labels"].append((moment, row))
        moments.append(moment)
    for row in cash_rows:
        moment = parse_time(_attr(row, "active_from"))
        if moment is None or moment > cutoff_limit:
            continue
        key = (_attr(row, "store_id"), _attr(row, "product_id"))
        grouped[key]["cash"].append((moment, row))
        moments.append(moment)
    for row in complaints:
        moment = parse_time(_attr(row, "complaint_time"))
        if moment is None or moment > cutoff_limit:
            continue
        key = (_attr(row, "store_id"), _attr(row, "product_id"))
        grouped[key]["complaints"].append((moment, row))
    for pair, blocks in price_blocks.items():
        grouped[pair]
        for block in blocks:
            if block.occurred_at is not None and block.occurred_at <= cutoff_limit:
                moments.append(block.occurred_at)
    return grouped, moments


def quality_snapshot(
    labels,
    cash_rows,
    complaints,
    *,
    invalid_pairs: set[tuple[str, str]],
    conflict_pairs: set[tuple[str, str]],
    block_times: dict[tuple[str, str], list[datetime]] | None = None,
    price_blocks: dict[tuple[str, str], list[PriceBlockEvent]] | None = None,
    timezone: str,
    as_of: datetime,
    part_id: str = "",
    continuous_calendar: bool = False,
) -> list[dict]:
    """Measured store-day cells. Days without observations are omitted.

    Sharded imports can preserve their historical dense per-part snapshots. A
    whole-file import uses the shared sparse calendar for spans over 366 days.
    """
    zone = ZoneInfo(timezone)
    cutoff_limit = parse_time(as_of)
    blocks = _quality_blocks(invalid_pairs, conflict_pairs, block_times, price_blocks)
    grouped, moments = _index_prices(labels, cash_rows, complaints, blocks, cutoff_limit)
    if not moments:
        return []
    reporting_moments = [
        moment
        for row in complaints
        if (moment := parse_time(_attr(row, "complaint_time"))) is not None and moment <= cutoff_limit
    ]
    reporting_moments.extend(moments)
    if continuous_calendar:
        first = min(moments).astimezone(zone).date()
        last = cutoff_limit.astimezone(zone).date()
        days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    else:
        days = reporting_days(
            reporting_moments,
            timezone=timezone,
            as_of=cutoff_limit,
            first_observed=min(moments),
        )
    cells = []
    for day in days:
        start, end = _bounds(day, zone)
        cutoff = min(cutoff_limit, end - timedelta(microseconds=1))
        if cutoff >= start:
            by_store: dict[str, list[dict]] = defaultdict(list)
            for pair, bucket in grouped.items():
                item = _classify(pair, bucket, cutoff, blocks.get(pair, ()), part_id)
                if item is not None:
                    by_store[pair[0]].append(item)
            for store_id, items in by_store.items():
                cells.append(_cell(store_id, day, items))
    cells.sort(key=lambda item: (item["store_id"], item["day"]))
    return cells


def quality_pairs_at(
    labels,
    cash_rows,
    complaints,
    *,
    invalid_pairs: set[tuple[str, str]],
    conflict_pairs: set[tuple[str, str]],
    block_times: dict[tuple[str, str], list[datetime]] | None = None,
    price_blocks: dict[tuple[str, str], list[PriceBlockEvent]] | None = None,
    timezone: str,
    as_of: datetime,
    store_id: str,
    day,
    part_id: str = "",
) -> list[dict]:
    """Pair-level classification for one store and one local day."""
    start, end = _bounds(day, ZoneInfo(timezone))
    cutoff = min(parse_time(as_of), end - timedelta(microseconds=1))
    if cutoff < start:
        return []
    blocks = _quality_blocks(invalid_pairs, conflict_pairs, block_times, price_blocks)
    grouped, _moments = _index_prices(labels, cash_rows, complaints, blocks, cutoff)
    items = []
    for pair, bucket in grouped.items():
        if pair[0] != store_id:
            continue
        item = _classify(pair, bucket, cutoff, blocks.get(pair, ()), part_id)
        if item is not None:
            items.append(item)
    items.sort(key=lambda item: (item["primary"], item["product_id"], item["label_row"] or 0))
    return items


def _latest(entries, cutoff):
    chosen = None
    chosen_at = None
    for moment, row in entries:
        if moment <= cutoff and (chosen_at is None or moment >= chosen_at):
            chosen, chosen_at = row, moment
    return chosen


def _classify(pair, bucket, cutoff, blocks, part_id):
    store_id, product_id = pair
    label = _latest(bucket["labels"], cutoff)
    cash = _latest(bucket["cash"], cutoff)
    visible_blocks = [
        block for block in blocks if block.occurred_at is None or block.occurred_at <= cutoff
    ]
    if label is None and cash is None and not any(
        block.occurred_at is not None for block in visible_blocks
    ):
        return None
    complaints = [row for moment, row in bucket["complaints"] if moment <= cutoff]
    reasons = [reason for reason in PRIMARY_ORDER if any(b.reason == reason for b in visible_blocks)]
    if label is None or cash is None:
        reasons.append("missing_price")
    label_price = _as_decimal(_attr(label, "price_label")) if label is not None else None
    cash_price = _as_decimal(_attr(cash, "cash_price")) if cash is not None else None
    discrepancy = (
        not reasons and label_price is not None and cash_price is not None and label_price != cash_price
    )
    primary = reasons[0] if reasons else "comparable"
    return {
        "store_id": store_id,
        "product_id": product_id,
        "primary": primary,
        "reasons": reasons or ["comparable"],
        "discrepancy": discrepancy,
        "label_price": label_price,
        "cash_price": cash_price,
        "label_row": None if label is None else _attr(label, "row_number"),
        "cash_row": None if cash is None else _attr(cash, "row_number"),
        "part_id": _attr(label, "part_id", None) or _attr(cash, "part_id", None) or part_id,
        "complaints": len(complaints),
        "block_events": [
            {
                "source": block.source,
                "row_number": block.row_number,
                "occurred_at": block.occurred_at,
                "reason": block.reason,
                "part_id": block.part_id or part_id,
            }
            for block in visible_blocks
            if block.source
        ],
    }


def _cell(store_id: str, day, items: list[dict]) -> dict:
    counts = {name: 0 for name in ("comparable", "missing_price", "conflict", "invalid")}
    discrepancies = 0
    complaints = 0
    for item in items:
        counts[item["primary"]] = counts.get(item["primary"], 0) + 1
        if item["discrepancy"]:
            discrepancies += 1
        complaints += item["complaints"]
    observed = len(items)
    comparable = counts["comparable"]
    return {
        "store_id": store_id,
        "day": day.isoformat(),
        "observed": observed,
        "comparable": comparable,
        "missing_price": counts["missing_price"],
        "conflict": counts["conflict"],
        "invalid": counts["invalid"],
        "discrepancies": discrepancies,
        "complaints": complaints,
        "coverage": round(comparable / observed, 6) if observed else None,
    }


def pair_snapshots(dataset, analysis, checks: list) -> list[dict]:
    """Current pair state at the analysis cutoff. Matches batch comparison."""
    as_of = analysis.as_of
    latest_label = {}
    latest_cash = {}
    for row in dataset.labels:
        if row.changed_at <= as_of:
            key = (row.store_id, row.product_id)
            current = latest_label.get(key)
            if current is None or row.changed_at >= current.changed_at:
                latest_label[key] = row
    for row in dataset.cash_prices:
        if row.active_from <= as_of:
            key = (row.store_id, row.product_id)
            current = latest_cash.get(key)
            if current is None or row.active_from >= current.active_from:
                latest_cash[key] = row
    current_checks = {}
    for check in checks:
        if check.ended_at is not None:
            continue
        key = (check.store_id, check.product_id)
        previous = current_checks.get(key)
        if previous is None or check.started_at >= previous.started_at:
            current_checks[key] = check
    rows = []
    for key in set(latest_label) | set(latest_cash) | set(current_checks):
        check = current_checks.get(key)
        label_row = latest_label.get(key)
        cash_row = latest_cash.get(key)
        label = None if label_row is None else label_row.price_label
        cash = None if cash_row is None else cash_row.cash_price
        if check is not None:
            if check.label_price is not None:
                label = check.label_price
            if check.cash_price is not None:
                cash = check.cash_price
            kind = position_kind(label, cash, check.reason_codes)
            status = check.status
            check_id = check.id
        else:
            kind = position_kind(label, cash, ())
            status = None
            check_id = None
        rows.append(
            {
                "store_id": key[0],
                "product_id": key[1],
                "label_price": label,
                "cash_price": cash,
                "kind": kind,
                "status": status,
                "check_id": check_id,
            }
        )
    return rows


def merge_pair_snapshot(stored: dict | None, incoming: dict) -> dict:
    """One latest state for a store–product pair inside a batch.

    A later fragment that carries a price updates the stored prices. A fragment
    with no price does not erase a priced state and must not become a second row.
    """
    if stored is None:
        return _snapshot_fields(incoming, incoming["label_price"], incoming["cash_price"])
    label = incoming["label_price"] if incoming["label_price"] is not None else stored["label_price"]
    cash = incoming["cash_price"] if incoming["cash_price"] is not None else stored["cash_price"]
    incoming_priced = incoming["label_price"] is not None or incoming["cash_price"] is not None
    stored_priced = stored["label_price"] is not None or stored["cash_price"] is not None
    if not incoming_priced and stored_priced:
        return _snapshot_fields(stored, stored["label_price"], stored["cash_price"])
    filled_from_both = incoming_priced and stored_priced and (
        incoming["label_price"] is None or incoming["cash_price"] is None
    )
    if filled_from_both:
        merged = _snapshot_fields(stored, label, cash)
        merged["kind"] = position_kind(label, cash, ())
        return merged
    return _snapshot_fields(incoming, label, cash)


def _snapshot_fields(source: dict, label, cash) -> dict:
    return {
        "store_id": source["store_id"],
        "product_id": source["product_id"],
        "label_price": label,
        "cash_price": cash,
        "kind": source["kind"],
        "status": source["status"],
        "check_id": source["check_id"],
        "part_id": source["part_id"],
    }
