"""Timeline, priority queue, daily risk map and batch comparison.

These helpers sit on top of stored checks and source rows. They do not change
prices or inspection statuses.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from .glossary import label_type_text

MISSING = frozenset({"source_conflict", "label_missing", "cash_price_missing"})
RISK_ORDER = {"high": 0, "medium": 1, "low": 2}
MAX_DENSE_REPORTING_DAYS = 366


def parse_time(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value))
    if moment.utcoffset() is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def reporting_days(observed, *, timezone: str, as_of: datetime, first_observed=None) -> list[date]:
    """Use daily dates for spans up to a year; longer spans stay observation-sparse.

    Sparse calendars include every observed local date plus the local as-of date.
    ``first_observed`` can keep the original calendar start independent of diagnostic
    dates added to the sparse set.
    """
    zone = ZoneInfo(timezone)
    cutoff = parse_time(as_of)
    observed_dates: set[date] = set()
    for value in observed:
        day = (
            value
            if isinstance(value, date) and not isinstance(value, datetime)
            else parse_time(value).astimezone(zone).date()
        )
        if day <= cutoff.astimezone(zone).date():
            observed_dates.add(day)
    if not observed_dates:
        return []
    first_value = first_observed if first_observed is not None else min(observed_dates)
    first = (
        first_value
        if isinstance(first_value, date) and not isinstance(first_value, datetime)
        else parse_time(first_value).astimezone(zone).date()
    )
    last = cutoff.astimezone(zone).date()
    if first > last:
        return []
    if (last - first).days + 1 <= MAX_DENSE_REPORTING_DAYS:
        return [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    return sorted(day for day in observed_dates | {last} if first <= day <= last)


def decimal(value):
    if value is None or value == "":
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def rubles(value, *, signed: bool = False) -> str:
    amount = decimal(value)
    if amount is None:
        return "—"
    sign = "+" if signed and amount > 0 else ("−" if amount < 0 else "")
    text = f"{abs(amount):.2f}".replace(".", ",")
    return f"{sign}{text} ₽"


def position_kind(label_price, cash_price, reason_codes) -> str:
    """Classify the price state used by batch comparison."""
    codes = set(reason_codes or ())
    if codes & MISSING or label_price is None or cash_price is None:
        return "insufficient"
    if label_price == cash_price and "price_difference" not in codes:
        return "aligned"
    return "discrepancy"


def comparison_group(previous: str | None, current: str) -> str:
    if current == "insufficient":
        return "insufficient"
    if current == "aligned":
        return "aligned"
    if previous == "discrepancy":
        return "repeating"
    if previous in (None, "aligned"):
        return "appeared"
    return "insufficient"


def priority_reasons(check) -> list[str]:
    reasons = []
    if check.risk == "high":
        reasons.append("Высокий риск")
    elif check.risk == "medium":
        reasons.append("Средний риск")
    else:
        reasons.append("Низкий риск")
    label, cash = check.label_price, check.cash_price
    if label is not None and cash is not None and cash > label:
        reasons.append("Касса дороже ценника")
    if check.complaint_ids:
        reasons.append("Есть обращение")
    if label is not None and cash is not None:
        reasons.append(f"Разница {rubles(cash - label, signed=True)}")
    return reasons


def priority_key(check):
    label, cash = check.label_price, check.cash_price
    comparable = label is not None and cash is not None
    difference = abs(cash - label) if comparable else Decimal(0)
    cash_higher = comparable and cash > label
    complaints = len(check.complaint_ids or [])
    return (
        RISK_ORDER.get(check.risk, 9),
        0 if cash_higher else 1,
        -complaints,
        -difference if comparable else Decimal(0),
        0 if comparable else 1,
        check.started_at,
        str(check.id),
    )


def visible_group(previous: str | None, current: str) -> str | None:
    """Keep pairs that disagree on at least one cutoff. Always-equal pairs stay out."""
    group = comparison_group(previous, current)
    if "discrepancy" not in {previous, current}:
        return None
    if group == "aligned" and previous != "discrepancy":
        return None
    return group


def select_priority(checks, store_id: str, limit: int = 5):
    chosen = [
        check
        for check in checks
        if check.store_id == store_id
        and check.status in ("open", "confirmed")
        and check.ended_at is None
    ]
    return sorted(chosen, key=priority_key)[:limit]


def _event(moment, kind, title, detail):
    return {"occurred_at": moment, "kind": kind, "title": title, "detail": detail}


def build_timeline(labels, cash_rows, complaints, *, as_of: datetime, print_delay: timedelta):
    """Events visible at an inclusive cutoff. Later observations stay hidden."""
    events = []
    visible_labels = []
    for row in labels:
        changed = parse_time(row.get("changed_at"))
        if changed is None or changed > as_of:
            continue
        visible_labels.append((changed, row))
        price = row.get("price_label")
        events.append(
            _event(
                changed,
                "label_change",
                "Изменение цены ценника",
                f"Цена по данным о ценнике {rubles(price)}. "
                f"Тип: {label_type_text(row.get('label_type'))}. Источник: {row.get('source') or '—'}.",
            )
        )
        printed = parse_time(row.get("printed_at"))
        if printed is not None and changed <= printed <= as_of:
            events.append(
                _event(
                    printed,
                    "printed",
                    "Отметка о печати",
                    "В журнале зарегистрирована печать. Фактическое размещение ценника подтверждает сотрудник.",
                )
            )
    for row in cash_rows:
        moment = parse_time(row.get("active_from"))
        if moment is None or moment > as_of:
            continue
        events.append(
            _event(
                moment,
                "cash_price",
                "Кассовая цена вступила в силу",
                f"Цена {rubles(row.get('cash_price'))}. Прайс-лист: {row.get('source_price_list') or '—'}.",
            )
        )
    for row in complaints:
        moment = parse_time(row.get("complaint_time"))
        if moment is None or moment > as_of:
            continue
        events.append(
            _event(
                moment,
                "complaint",
                "Обращение",
                f"Номер {row.get('case_id') or '—'}. {row.get('text') or ''}".strip(),
            )
        )
    if visible_labels:
        changed, active = max(visible_labels, key=lambda item: item[0])
        printed = parse_time(active.get("printed_at"))
        printed_known = printed is not None and changed <= printed <= as_of
        deadline = changed + print_delay
        if deadline <= as_of and (not printed_known or printed > deadline):
            events.append(
                _event(
                    deadline,
                    "print_deadline",
                    "Срок печати истёк",
                    "К этому моменту отметки о своевременной печати нет.",
                )
            )
        if not printed_known:
            events.append(
                _event(
                    as_of,
                    "print_missing",
                    "Отметки о печати нет",
                    "На момент среза журнал не содержит отметку о печати этого ценника.",
                )
            )
    order = {
        "cash_price": 0,
        "label_change": 1,
        "print_deadline": 2,
        "printed": 3,
        "complaint": 4,
        "print_missing": 5,
    }
    return sorted(events, key=lambda item: (item["occurred_at"], order[item["kind"]]))


def _bounds(day, zone: ZoneInfo):
    start = datetime.combine(day, time.min, tzinfo=zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def heatmap(checks, source_moments: dict[str, list[datetime]], *, timezone: str, as_of: datetime):
    zone = ZoneInfo(timezone)
    as_of = as_of.astimezone(UTC)
    observed = [moment.astimezone(UTC) for moments in source_moments.values() for moment in moments]
    observed = [moment for moment in observed if moment <= as_of]
    if not observed:
        return {"days": [], "rows": []}
    first = min(observed).astimezone(zone).date()
    diagnostic_moments = []
    for check in checks:
        if "price_difference" not in (check.reason_codes or []) or check.started_at > as_of:
            continue
        diagnostic_moments.append(check.started_at)
        if check.ended_at is not None and check.ended_at <= as_of:
            diagnostic_moments.append(check.ended_at)
    days = reporting_days(
        [*observed, *diagnostic_moments],
        timezone=timezone,
        as_of=as_of,
        first_observed=first,
    )
    stores = sorted(set(source_moments) | {check.store_id for check in checks})
    priced = [check for check in checks if "price_difference" in (check.reason_codes or [])]
    rows = []
    for store_id in stores:
        source_days = {moment.astimezone(zone).date() for moment in source_moments.get(store_id, []) if moment <= as_of}
        cells = []
        for day in days:
            start, end = _bounds(day, zone)
            products = {
                check.product_id
                for check in priced
                if check.store_id == store_id
                and check.started_at <= as_of
                and check.started_at < end
                and (check.ended_at is None or check.ended_at > start)
            }
            if not products and day not in source_days:
                cells.append({"day": day.isoformat(), "count": None})
            else:
                cells.append({"day": day.isoformat(), "count": len(products)})
        rows.append({"store_id": store_id, "cells": cells})
    return {"days": [day.isoformat() for day in days], "rows": rows}


def overlaps_day(check, day, timezone: str, as_of: datetime) -> bool:
    if "price_difference" not in (check.reason_codes or []) or check.started_at > as_of:
        return False
    start, end = _bounds(day, ZoneInfo(timezone))
    return check.started_at < end and (check.ended_at is None or check.ended_at > start)
