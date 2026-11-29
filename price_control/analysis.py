"""Reconstruct the price and print evidence available at each observation time."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from .inputs import CashRow, Dataset, LabelRow

Position = tuple[str, str]
PROMO_TYPES = frozenset({"promo", "promotion", "промо", "акция", "акционный", "акционная"})
ANALYSIS_REVISION = 2
PRINT_CODES = frozenset({"print_late", "print_pending", "print_time_invalid"})


@dataclass(frozen=True)
class Finding:
    store_id: str
    product_id: str
    started_at: datetime
    ended_at: datetime | None
    reason_codes: tuple[str, ...]
    risk: str
    label_price: Decimal | None
    cash_price: Decimal | None
    label_type: str | None
    label_row: int | None
    cash_row: int | None
    complaint_ids: tuple[str, ...]
    recommendation: str
    label_changed_at: datetime | None = None
    printed_at: datetime | None = None
    cash_active_from: datetime | None = None
    label_source: str | None = None
    cash_source: str | None = None


@dataclass
class Analysis:
    as_of: datetime
    findings: list[Finding]
    promo_positions: set[Position]
    promo_mismatches: set[Position]


@dataclass
class _Event:
    label: LabelRow | None = None
    cash: CashRow | None = None
    complaint_ids: list[str] = field(default_factory=list)
    price_blocked: bool = False


@dataclass(frozen=True)
class _Evidence:
    label: LabelRow | None
    cash: CashRow | None
    printed_at: datetime | None
    reasons: tuple[str, ...]

    @property
    def promo(self) -> bool:
        return self.label is not None and self.label.label_type.strip().casefold() in PROMO_TYPES


@dataclass
class _Episode:
    start: datetime
    evidence: _Evidence
    complaint_ids: list[str] = field(default_factory=list)
    first_complaint_at: datetime | None = None


def _evidence(
    label: LabelRow | None,
    cash: CashRow | None,
    blocked: bool,
    moment: datetime,
    print_delay: timedelta,
) -> _Evidence:
    if blocked:
        return _Evidence(None, None, None, ("source_conflict",))

    reasons = []
    if label is None:
        reasons.append("label_missing")
    if cash is None:
        reasons.append("cash_price_missing")
    if label is not None and cash is not None and label.price_label != cash.cash_price:
        reasons.append("price_difference")

    printed = None
    if label is not None:
        if label.printed_at is not None and label.printed_at < label.changed_at:
            reasons.append("print_time_invalid")
        elif label.printed_at is not None and label.printed_at <= moment:
            printed = label.printed_at
            if printed - label.changed_at > print_delay:
                reasons.append("print_late")
        elif moment - label.changed_at >= print_delay:
            reasons.append("print_pending")
    return _Evidence(label, cash, printed, tuple(reasons))


def _finding(
    position: Position,
    episode: _Episode,
    end: datetime | None,
    previous_complaints: set[str],
) -> Finding | None:
    state = episode.evidence
    complaint_ids = tuple(dict.fromkeys(episode.complaint_ids))
    if not state.reasons and not complaint_ids:
        return None

    reasons = list(state.reasons)
    if complaint_ids:
        reasons.append("complaint")
        previous_complaints.update(complaint_ids)
        if len(previous_complaints) > 1:
            reasons.append("repeated_complaints")

    label, cash = state.label, state.cash
    price_differs = "price_difference" in reasons
    checkout_higher = label is not None and cash is not None and cash.cash_price > label.price_label
    if "repeated_complaints" in reasons or (
        price_differs and (checkout_higher or state.promo or complaint_ids)
    ):
        risk = "high"
    elif price_differs or complaint_ids or state.promo or set(reasons) - PRINT_CODES:
        risk = "medium"
    else:
        risk = "low"

    actions = []
    if {"source_conflict", "label_missing", "cash_price_missing"}.intersection(reasons):
        actions.append("Сверить версии цен и восполнить данные в источниках.")
    if price_differs or complaint_ids:
        actions.append("Проверить цену на кассе и ценник на полке.")
    if PRINT_CODES.intersection(reasons):
        actions.append("Проверить журнал печати и размещение ценника на полке.")

    return Finding(
        store_id=position[0],
        product_id=position[1],
        started_at=episode.start if state.reasons else episode.first_complaint_at or episode.start,
        ended_at=end,
        reason_codes=tuple(reasons),
        risk=risk,
        label_price=label.price_label if label else None,
        cash_price=cash.cash_price if cash else None,
        label_type=label.label_type if label else None,
        label_row=label.row_number if label else None,
        cash_row=cash.row_number if cash else None,
        complaint_ids=complaint_ids,
        recommendation=" ".join(actions),
        label_changed_at=label.changed_at if label else None,
        printed_at=state.printed_at,
        cash_active_from=cash.active_from if cash else None,
        label_source=label.source if label else None,
        cash_source=cash.source_price_list if cash else None,
    )


def _price_block_times(dataset: Dataset) -> dict[Position, list[datetime]]:
    times = dict(dataset.block_times)
    for position, blocks in dataset.price_blocks.items():
        times[position] = [block.occurred_at for block in blocks if block.occurred_at is not None]
    return times


def _last_observation(dataset: Dataset, block_times: dict[Position, list[datetime]]) -> datetime:
    observation_times = [row.changed_at for row in dataset.labels]
    observation_times.extend(
        row.printed_at
        for row in dataset.labels
        if row.printed_at is not None and row.printed_at >= row.changed_at
    )
    observation_times.extend(row.active_from for row in dataset.cash_prices)
    observation_times.extend(row.complaint_time for row in dataset.complaints)
    observation_times.extend(moment for times in block_times.values() for moment in times)
    return max(observation_times, default=datetime(1970, 1, 1, tzinfo=UTC))


def _timeline(
    dataset: Dataset, cutoff: datetime, delay: timedelta, block_times: dict[Position, list[datetime]]
) -> dict[Position, dict[datetime, _Event]]:
    timeline = defaultdict(lambda: defaultdict(_Event))
    for row in dataset.labels:
        if row.changed_at > cutoff:
            continue
        events = timeline[(row.store_id, row.product_id)]
        events[row.changed_at].label = row
        if delay <= cutoff - row.changed_at:
            events.setdefault(row.changed_at + delay, _Event())
        if row.printed_at is not None and row.changed_at <= row.printed_at <= cutoff:
            events.setdefault(row.printed_at, _Event())
    for row in dataset.cash_prices:
        if row.active_from <= cutoff:
            timeline[(row.store_id, row.product_id)][row.active_from].cash = row
    for row in dataset.complaints:
        if row.complaint_time <= cutoff:
            timeline[(row.store_id, row.product_id)][row.complaint_time].complaint_ids.append(
                row.case_id
            )
    for position, times in block_times.items():
        for moment in times:
            if moment <= cutoff:
                timeline[position][moment].price_blocked = True
    return timeline


def analyze(
    dataset: Dataset, *, as_of: datetime | None = None, print_delay_minutes: int = 120
) -> Analysis:
    """Build half-open evidence episodes through an inclusive observation cutoff."""
    if type(print_delay_minutes) is not int or print_delay_minutes < 0:
        raise ValueError("print_delay_minutes must be a non-negative integer")
    try:
        delay = timedelta(minutes=print_delay_minutes)
    except OverflowError as exc:
        raise ValueError("print_delay_minutes is out of range") from exc
    if as_of is not None and as_of.utcoffset() is None:
        raise ValueError("as_of must include a timezone offset")
    block_times = _price_block_times(dataset)
    cutoff = (_last_observation(dataset, block_times) if as_of is None else as_of).astimezone(UTC)
    result = Analysis(cutoff, [], set(), set())

    for position, events in sorted(_timeline(dataset, cutoff, delay, block_times).items()):
        label = cash = episode = None
        previous_complaints: set[str] = set()
        price_blocks = dataset.price_blocks.get(position)
        blocked = (
            any(block.occurred_at is None for block in price_blocks)
            if price_blocks
            else position in dataset.blocked_positions and not block_times.get(position)
        )
        for moment, event in sorted(events.items()):
            label = event.label or label
            cash = event.cash or cash
            blocked = blocked or event.price_blocked
            state = _evidence(label, cash, blocked, moment, delay)
            if state.promo and state.cash is not None:
                result.promo_positions.add(position)
                if "price_difference" in state.reasons:
                    result.promo_mismatches.add(position)
            if episode is None or episode.evidence != state:
                if episode is not None:
                    finding = _finding(position, episode, moment, previous_complaints)
                    if finding is not None:
                        result.findings.append(finding)
                episode = _Episode(moment, state)
            if event.complaint_ids:
                episode.complaint_ids.extend(event.complaint_ids)
                if episode.first_complaint_at is None:
                    episode.first_complaint_at = moment

        if episode is not None:
            finding = _finding(position, episode, None, previous_complaints)
            if finding is not None:
                result.findings.append(finding)

    return result
