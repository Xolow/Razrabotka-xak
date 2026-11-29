"""Local calendar bounds and import validation for observation dates."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

if TYPE_CHECKING:
    from .inputs import Dataset

MAX_UNBOUNDED_DAYS = 366


@dataclass(frozen=True)
class ObservationPeriod:
    start: date
    end: date

    def __post_init__(self) -> None:
        if type(self.start) is not date or type(self.end) is not date:
            raise ValueError("Период наблюдения задаётся локальными календарными датами.")
        if self.start > self.end:
            raise ValueError("Начало периода наблюдения должно быть не позднее конца.")

    def contains(self, moment: datetime, zone: ZoneInfo) -> bool:
        observed_on = _local_date(moment, zone)
        return self.start <= observed_on <= self.end

    def cutoff(self, zone: ZoneInfo) -> datetime:
        if self.end == date.max:
            return datetime.combine(self.end, time.max, zone).astimezone(UTC)
        next_midnight = datetime.combine(self.end + timedelta(days=1), time.min, zone)
        return next_midnight.astimezone(UTC) - timedelta(microseconds=1)

    def payload(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}


def _date(value: date | str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if parsed.isoformat() == value:
                return parsed
    raise ValueError("Введите даты периода наблюдения в формате ГГГГ-ММ-ДД.")


def make_period(start: date | str | None, end: date | str | None) -> ObservationPeriod | None:
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise ValueError("Укажите обе даты периода наблюдения.")
    return ObservationPeriod(_date(start), _date(end))


def _local_date(moment: datetime, zone: ZoneInfo) -> date:
    if moment.utcoffset() is None:
        raise ValueError("Для времени наблюдения укажите смещение часового пояса.")
    try:
        return moment.astimezone(zone).date()
    except OverflowError as error:
        raise ValueError("Дата наблюдения выходит за допустимый календарный диапазон.") from error


def _times(dataset: Dataset) -> Iterator[datetime]:
    for row in dataset.labels:
        yield row.changed_at
        if row.printed_at is not None:
            yield row.printed_at
    yield from (row.active_from for row in dataset.cash_prices)
    yield from (row.complaint_time for row in dataset.complaints)
    for pair, moments in dataset.block_times.items():
        if pair not in dataset.price_blocks:
            yield from moments
    for events in dataset.price_blocks.values():
        yield from (event.occurred_at for event in events if event.occurred_at is not None)


def observation_bounds(dataset: Dataset, zone: ZoneInfo) -> tuple[date | None, date | None]:
    first = last = None
    for moment in _times(dataset):
        observed_on = _local_date(moment, zone)
        first = observed_on if first is None else min(first, observed_on)
        last = observed_on if last is None else max(last, observed_on)
    return first, last


def validate_observations(
    dataset: Dataset,
    timezone: str,
    *,
    as_of: datetime | None,
    period: ObservationPeriod | None,
) -> None:
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"Неизвестный часовой пояс: {timezone}.") from error

    today = datetime.now(zone).date()
    if as_of is not None and _local_date(as_of, zone) > today:
        raise ValueError("Срез не может приходиться на будущую дату в часовом поясе загрузки.")
    if period is not None:
        if period.end > today:
            raise ValueError("Выберите конец периода наблюдения не позднее сегодняшней даты.")
        if as_of is not None and not period.contains(as_of, zone):
            raise ValueError("Укажите дату среза внутри периода наблюдения.")
        return

    first, last = observation_bounds(dataset, zone)
    if last is not None and last > today:
        raise ValueError(
            "В исходных данных есть будущие даты. Укажите календарный период наблюдения."
        )
    if first is not None and last is not None and (last - first).days >= MAX_UNBOUNDED_DAYS:
        raise ValueError(
            f"Наблюдения охватывают более {MAX_UNBOUNDED_DAYS} календарных дней. "
            "Укажите начало и конец периода наблюдения."
        )
