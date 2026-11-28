from collections import Counter
from datetime import UTC, datetime
from uuid import UUID

import httpx
from club.config import Settings
from club.web import ApiError
from pydantic import BaseModel, TypeAdapter, ValidationError

from analytics_service.reports import event_statistics, with_participants
from analytics_service.schemas import EventDetail, EventReport, EventState, RegistrationState


class HistoricalEvent(BaseModel):
    event: EventState
    registrations: list[RegistrationState]
    unknown_registrations: int


snapshots_adapter = TypeAdapter(list[HistoricalEvent])


def validate_cutoff(as_of: str | None, history_at: datetime | None) -> None:
    if as_of is not None and history_at is not None:
        raise ApiError(422, "VALIDATION_ERROR", "Укажите только одну дату отчёта")
    if history_at is not None and history_at > datetime.now(UTC):
        raise ApiError(422, "VALIDATION_ERROR", "Исторический срез доступен на прошедшее время")


async def snapshots(
    settings: Settings, client: httpx.AsyncClient, at: datetime, event_id: UUID | None = None
) -> list[HistoricalEvent]:
    params = {"at": at.isoformat()}
    if event_id is not None:
        params["event_id"] = str(event_id)
    try:
        response = await client.get(
            f"{settings.event_url.rstrip('/')}/internal/events/history",
            params=params,
            headers={"X-Internal-Token": settings.internal_token},
        )
        return snapshots_adapter.validate_json(response.raise_for_status().content)
    except (httpx.HTTPError, ValidationError) as error:
        raise ApiError(
            503, "SERVICE_UNAVAILABLE", "История мероприятий временно недоступна"
        ) from error


def historical_report(snapshot: HistoricalEvent, at: datetime) -> EventReport:
    counts = Counter(row.status for row in snapshot.registrations)
    report = event_statistics(
        snapshot.event, counts["REGISTERED"], counts["ATTENDED"], counts["CANCELLED"], at
    )
    report.history_at = at
    report.unknown_registrations = snapshot.unknown_registrations
    if snapshot.unknown_registrations:
        report.available_places = None
        report.occupancy_rate = None
        report.attendance_rate = None
        report.unconfirmed_attendance = None
        report.no_show = None
    return report


async def historical_detail(
    settings: Settings, client: httpx.AsyncClient, at: datetime, event_id: UUID
) -> EventDetail:
    records = await snapshots(settings, client, at, event_id)
    if not records:
        raise ApiError(404, "EVENT_NOT_FOUND_AT_DATE", "Мероприятие отсутствует на указанную дату")
    snapshot = records[0]
    return await with_participants(
        settings,
        client,
        historical_report(snapshot, at),
        [row for row in snapshot.registrations if row.status != "CANCELLED"],
    )


async def historical_list(
    settings: Settings,
    client: httpx.AsyncClient,
    at: datetime,
    *,
    past_only: bool = False,
) -> list[EventReport]:
    return [
        historical_report(snapshot, at)
        for snapshot in await snapshots(settings, client, at)
        if not past_only or snapshot.event.event_datetime <= at
    ]
