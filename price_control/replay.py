"""Read-only reconstruction of one store–product pair at an earlier moment.

The slice reuses the same evidence rules as analysis. It does not write checks,
statuses or audit rows.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .analysis import analyze
from .features import build_timeline, decimal, parse_time
from .inputs import CashRow, ComplaintRow, Dataset, LabelRow, PriceBlockEvent, remember_price_block

ComparisonState = str
PrintState = str
_BLOCK_RECOMMENDATION = "Сверить версии цен и восполнить данные в источниках."


class ReplayQueryError(ValueError):
    """The requested moment cannot be used as a history cutoff."""


def parse_replay_moment(value: str | None, batch_as_of: datetime) -> datetime:
    """Accept an inclusive ISO-8601 instant at or before the batch cutoff."""
    limit = batch_as_of.astimezone(UTC)
    if value is None or not value.strip():
        return limit
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ReplayQueryError("Дата должна быть в формате ISO-8601") from exc
    if parsed.utcoffset() is None:
        raise ReplayQueryError("Дата должна включать смещение часового пояса")
    try:
        moment = parsed.astimezone(UTC)
    except (OverflowError, ValueError) as exc:
        raise ReplayQueryError("Дата вне допустимого диапазона") from exc
    if moment > limit:
        raise ReplayQueryError("Момент перемотки не может быть позже среза загрузки")
    return moment


def _money(value) -> Decimal | None:
    amount = decimal(value)
    if amount is None:
        return None
    return amount.quantize(Decimal("0.01"))


def _instant(value) -> datetime | None:
    moment = parse_time(value)
    return None if moment is None else moment.astimezone(UTC)


def _pair_rows(rows: list[dict], store_id: str, product_id: str) -> list[dict]:
    return [
        row
        for row in rows
        if str(row.get("store_id")) == store_id and str(row.get("product_id")) == product_id
    ]


def _labels(rows: list[dict]) -> list[LabelRow]:
    built = []
    for row in rows:
        changed = _instant(row.get("changed_at"))
        price = _money(row.get("price_label"))
        if changed is None or price is None:
            continue
        built.append(
            LabelRow(
                store_id=str(row.get("store_id")),
                product_id=str(row.get("product_id")),
                price_label=price,
                label_type=str(row.get("label_type") or ""),
                changed_at=changed,
                printed_at=_instant(row.get("printed_at")),
                source=str(row.get("source") or ""),
                row_number=int(row.get("row_number") or 0),
            )
        )
    built.sort(key=lambda item: (item.changed_at, item.row_number, item.source))
    return built


def _cash(rows: list[dict]) -> list[CashRow]:
    built = []
    for row in rows:
        moment = _instant(row.get("active_from"))
        price = _money(row.get("cash_price"))
        if moment is None or price is None:
            continue
        built.append(
            CashRow(
                store_id=str(row.get("store_id")),
                product_id=str(row.get("product_id")),
                cash_price=price,
                active_from=moment,
                source_price_list=str(row.get("source_price_list") or ""),
                row_number=int(row.get("row_number") or 0),
            )
        )
    built.sort(key=lambda item: (item.active_from, item.row_number, item.source_price_list))
    return built


def _complaints(rows: list[dict]) -> list[ComplaintRow]:
    built = []
    for row in rows:
        moment = _instant(row.get("complaint_time"))
        if moment is None:
            continue
        built.append(
            ComplaintRow(
                case_id=str(row.get("case_id") or ""),
                store_id=str(row.get("store_id")),
                product_id=str(row.get("product_id")),
                complaint_time=moment,
                text=str(row.get("text") or ""),
                row_number=int(row.get("row_number") or 0),
            )
        )
    built.sort(key=lambda item: (item.complaint_time, item.row_number, item.case_id))
    return built


def _blocked_at(events: list[dict], moment: datetime) -> bool:
    if not events:
        return False
    dated = []
    for event in events:
        occurred = _instant(event.get("occurred_at"))
        if occurred is None:
            return True
        dated.append(occurred)
    return any(occurred <= moment for occurred in dated)


def _legacy(events: list[dict]) -> bool:
    return any(_instant(event.get("occurred_at")) is None for event in events)


def _dataset(
    labels: list[LabelRow],
    cash_rows: list[CashRow],
    complaints: list[ComplaintRow],
    events: list[dict],
    store_id: str,
    product_id: str,
) -> Dataset:
    dataset = Dataset(labels=labels, cash_prices=cash_rows, complaints=complaints)
    pair = (store_id, product_id)
    for event in events:
        remember_price_block(
            dataset,
            pair,
            PriceBlockEvent(
                reason=str(event.get("reason") or "conflict"),
                occurred_at=_instant(event.get("occurred_at")),
                source=str(event.get("source") or ""),
                row_number=int(event.get("row_number") or 0),
                part_id=str(event.get("part_id") or ""),
            ),
        )
    return dataset


def _visible(labels: list[LabelRow], cash_rows: list[CashRow], moment: datetime):
    label = next((row for row in reversed(labels) if row.changed_at <= moment), None)
    cash = next((row for row in reversed(cash_rows) if row.active_from <= moment), None)
    return label, cash


def _print_state(label: LabelRow | None, moment: datetime, delay: timedelta):
    if label is None:
        return "unavailable", None
    printed = label.printed_at
    if printed is not None and printed < label.changed_at:
        return "invalid", printed
    if printed is not None and printed <= moment:
        late = printed - label.changed_at > delay
        return ("printed_late" if late else "printed_on_time"), printed
    if moment - label.changed_at >= delay:
        return "overdue", None
    return "waiting", None


def _comparison(label_price: Decimal | None, cash_price: Decimal | None) -> str:
    if label_price is None and cash_price is None:
        return "no_data"
    if label_price is None or cash_price is None:
        return "missing_price"
    if label_price != cash_price:
        return "mismatch"
    return "matched"


def replay_slice(
    *,
    labels: list[dict],
    cash_rows: list[dict],
    complaints: list[dict],
    block_events: list[dict] | None,
    as_of: datetime,
    batch_as_of: datetime,
    print_delay_minutes: int,
    store_id: str,
    product_id: str,
) -> dict:
    """Return the pair as it was known at an inclusive cutoff."""
    moment = as_of.astimezone(UTC)
    limit = batch_as_of.astimezone(UTC)
    delay = timedelta(minutes=print_delay_minutes)
    label_rows = _labels(_pair_rows(labels, store_id, product_id))
    cash = _cash(_pair_rows(cash_rows, store_id, product_id))
    complaint_rows = _complaints(_pair_rows(complaints, store_id, product_id))
    events = list(block_events or [])
    dataset = _dataset(label_rows, cash, complaint_rows, events, store_id, product_id)
    result = analyze(dataset, as_of=moment, print_delay_minutes=print_delay_minutes)
    open_finding = next((item for item in reversed(result.findings) if item.ended_at is None), None)
    blocked = _blocked_at(events, moment) or (
        open_finding is not None and "source_conflict" in open_finding.reason_codes
    )
    visible_label, visible_cash = _visible(label_rows, cash, moment)

    if blocked:
        comparison = "blocked"
        label_price = cash_price = difference = None
        label_changed_at = cash_active_from = label_printed_at = None
        print_state = "unavailable"
    else:
        label_price = _money(visible_label.price_label) if visible_label else None
        cash_price = _money(visible_cash.cash_price) if visible_cash else None
        label_changed_at = visible_label.changed_at if visible_label else None
        cash_active_from = visible_cash.active_from if visible_cash else None
        print_state, label_printed_at = _print_state(visible_label, moment, delay)
        if open_finding is not None:
            label_price = _money(open_finding.label_price)
            cash_price = _money(open_finding.cash_price)
            label_changed_at = open_finding.label_changed_at
            cash_active_from = open_finding.cash_active_from
            if label_price is None:
                print_state, label_printed_at = "unavailable", None
        difference = None if label_price is None or cash_price is None else cash_price - label_price
        comparison = _comparison(label_price, cash_price)

    if open_finding is not None:
        reason_codes = list(open_finding.reason_codes)
        risk = open_finding.risk
        recommendation = open_finding.recommendation or None
    elif blocked:
        reason_codes = ["source_conflict"]
        risk = "medium"
        recommendation = _BLOCK_RECOMMENDATION
    else:
        reason_codes = []
        risk = None
        recommendation = None

    timeline = build_timeline(
        _pair_rows(labels, store_id, product_id),
        _pair_rows(cash_rows, store_id, product_id),
        _pair_rows(complaints, store_id, product_id),
        as_of=moment,
        print_delay=delay,
    )
    bounds = []
    for row in label_rows:
        if row.changed_at <= limit:
            bounds.append(row.changed_at)
    for row in cash:
        if row.active_from <= limit:
            bounds.append(row.active_from)
    for row in complaint_rows:
        if row.complaint_time <= limit:
            bounds.append(row.complaint_time)
    for event in events:
        occurred = _instant(event.get("occurred_at"))
        if occurred is not None and occurred <= limit:
            bounds.append(occurred)

    return {
        "as_of": moment,
        "range_start": min(bounds) if bounds else None,
        "range_end": limit,
        "comparison_state": comparison,
        "label_price": label_price,
        "cash_price": cash_price,
        "cash_minus_label": difference,
        "label_changed_at": label_changed_at,
        "cash_active_from": cash_active_from,
        "label_printed_at": label_printed_at,
        "print_state": print_state,
        "reason_codes": reason_codes,
        "risk": risk,
        "recommendation": recommendation,
        "events": timeline,
        "legacy_block_without_timestamp": _legacy(events),
    }
