from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from club.config import Settings
from club.db import Database
from club.web import ApiError
from openpyxl import Workbook
from sqlalchemy import func, select

from analytics_service.models import EventProjection as Event
from analytics_service.models import RegistrationProjection as Registration
from analytics_service.models import StudentProjection
from analytics_service.schemas import Dashboard, EventDetail, EventReport, EventState, Participant


def report_date(value: str | None, timezone: str) -> datetime:
    zone = ZoneInfo(timezone)
    if value is None:
        return datetime.now(UTC)
    try:
        if len(value) == 10:
            day = date.fromisoformat(value) + timedelta(days=1)
            return datetime.combine(day, time.min, zone) - timedelta(microseconds=1)
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=zone)
        return parsed
    except (ValueError, OverflowError) as error:
        raise ApiError(
            422, "VALIDATION_ERROR", "Укажите дату или дату и время в формате ISO 8601"
        ) from error


def event_statistics(
    event: EventState, registered: int, attended: int, cancelled: int, as_of: datetime
) -> EventReport:
    occupied = registered + attended
    past = event.event_datetime <= as_of
    closed = past and event.attendance_closed_at is not None and event.attendance_closed_at <= as_of
    return EventReport(
        **event.model_dump(),
        occupied_places=occupied,
        available_places=event.capacity - occupied,
        active_registrations=occupied,
        attended=attended,
        cancelled=cancelled,
        occupancy_rate=round(100 * occupied / event.capacity, 2),
        attendance_rate=round(100 * attended / occupied, 2) if past and occupied else None,
        unconfirmed_attendance=(0 if closed else registered) if past else None,
        no_show=registered if closed else None,
    )


def counts():
    return [
        func.count().filter(Registration.status == status).label(status.lower())
        for status in ("REGISTERED", "ATTENDED", "CANCELLED")
    ]


def report_query():
    aggregates = select(Registration.event_id, *counts()).group_by(Registration.event_id).subquery()
    return select(
        Event,
        func.coalesce(aggregates.c.registered, 0),
        func.coalesce(aggregates.c.attended, 0),
        func.coalesce(aggregates.c.cancelled, 0),
    ).outerjoin(aggregates, Event.id == aggregates.c.event_id)


def from_row(row, as_of: datetime) -> EventReport:
    event, registered, attended, cancelled = row
    return event_statistics(
        EventState.model_validate(event, from_attributes=True),
        registered,
        attended,
        cancelled,
        as_of,
    )


async def dashboard(database: Database) -> Dashboard:
    async with database.sessions() as session:
        students = await session.scalar(
            select(func.count())
            .select_from(StudentProjection)
            .where(StudentProjection.archived.is_(False))
        )
        events = await session.scalar(select(func.count()).select_from(Event))
        registered, attended, cancelled = (
            await session.execute(
                select(*counts()).join_from(Registration, Event, Registration.event_id == Event.id)
            )
        ).one()
    return Dashboard(
        students=students,
        events=events,
        active_registrations=registered + attended,
        attended=attended,
        cancelled=cancelled,
    )


async def list_reports(
    database: Database,
    as_of: datetime,
    *,
    limit: int,
    offset: int,
    past_only: bool = False,
) -> tuple[list[EventReport], int]:
    predicate = [Event.event_datetime <= as_of] if past_only else []
    query = report_query().where(*predicate).order_by(Event.event_datetime, Event.id)
    async with database.sessions() as session:
        rows = (await session.execute(query.limit(limit).offset(offset))).all()
        total = await session.scalar(select(func.count()).select_from(Event).where(*predicate))
    return [from_row(row, as_of) for row in rows], total


async def student_names(
    settings: Settings, client: httpx.AsyncClient, ids: list[str]
) -> dict[str, dict]:
    names = {}
    try:
        for offset in range(0, len(ids), 1000):
            response = await client.post(
                f"{settings.student_url}/internal/students/query",
                headers={"X-Internal-Token": settings.internal_token},
                json={"ids": ids[offset : offset + 1000]},
            )
            for item in response.raise_for_status().json()["students"]:
                names[item["id"]] = item
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise ApiError(
            503, "SERVICE_UNAVAILABLE", "Список студентов временно недоступен"
        ) from error
    return names


async def event_detail(
    database: Database,
    settings: Settings,
    client: httpx.AsyncClient,
    event_id: UUID,
    as_of: datetime,
) -> EventDetail:
    async with database.sessions.begin() as session:
        connection = await session.connection(
            execution_options={"isolation_level": "REPEATABLE READ"}
        )
        row = (await connection.execute(select(Event.id).where(Event.id == event_id))).first()
        if row is None:
            raise ApiError(404, "EVENT_NOT_FOUND", "Мероприятие отсутствует в отчётах")
        summary = from_row(
            (await session.execute(report_query().where(Event.id == event_id))).one(), as_of
        )
        registrations = list(
            await session.scalars(
                select(Registration)
                .where(Registration.event_id == event_id, Registration.status != "CANCELLED")
                .order_by(Registration.id)
            )
        )
    return await with_participants(settings, client, summary, registrations)


async def with_participants(
    settings: Settings, client: httpx.AsyncClient, summary: EventReport, registrations
) -> EventDetail:
    names = await student_names(
        settings, client, sorted({str(row.student_id) for row in registrations})
    )
    participants = [
        Participant.model_validate(row, from_attributes=True).model_copy(
            update={
                "full_name": names.get(str(row.student_id), {}).get("full_name"),
                "group_name": names.get(str(row.student_id), {}).get("group_name"),
            }
        )
        for row in registrations
    ]
    participants.sort(key=lambda row: (row.full_name or "", row.id))
    unconfirmed = (
        [row for row in participants if row.status == "REGISTERED"]
        if summary.unconfirmed_attendance
        else []
    )
    no_show = [row for row in participants if row.status == "REGISTERED"] if summary.no_show else []
    return EventDetail(
        **summary.model_dump(),
        participants=participants,
        unconfirmed_participants=unconfirmed,
        no_show_participants=no_show,
    )


def excel_row(sheet, values) -> None:
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def workbook(reports: list[EventReport], timezone: str, detail: EventDetail | None = None) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Мероприятия"
    excel_row(
        sheet,
        [
            "Идентификатор",
            "Мероприятие",
            "Дата и время",
            "Вместимость",
            "Действующие",
            "Посетили",
            "Отменены",
            "Свободно",
            "Заполненность, %",
            "Посещаемость, %",
            "Посещение не подтверждено",
            "Не явились",
            "Состояние на дату",
            "Регистрации с неизвестным статусом",
        ],
    )
    for event in reports:
        excel_row(
            sheet,
            [
                event.external_id or str(event.id),
                event.title,
                event.event_datetime.astimezone(ZoneInfo(timezone)).replace(tzinfo=None),
                event.capacity,
                event.active_registrations,
                event.attended,
                event.cancelled,
                event.available_places,
                event.occupancy_rate,
                event.attendance_rate,
                event.unconfirmed_attendance,
                event.no_show,
                event.history_at.isoformat() if event.history_at else None,
                event.unknown_registrations,
            ],
        )
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    if detail:
        for name, rows in [
            ("Участники", detail.participants),
            ("Неподтверждённые посещения", detail.unconfirmed_participants),
            ("Неявки", detail.no_show_participants),
        ]:
            people = book.create_sheet(name)
            excel_row(people, ["Регистрация", "Студент", "Группа", "Статус"])
            for person in rows:
                excel_row(
                    people,
                    [
                        person.external_id or str(person.id),
                        person.full_name,
                        person.group_name,
                        person.status,
                    ],
                )
            people.freeze_panes = "A2"
            people.auto_filter.ref = people.dimensions
    result = BytesIO()
    book.save(result)
    return result.getvalue()
