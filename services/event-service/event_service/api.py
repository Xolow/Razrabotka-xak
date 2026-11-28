from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

import httpx
from club.config import Settings
from club.security import internal, organizer
from club.web import ApiError, Page
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_service.events import (
    attendance_history,
    create_event,
    event_availability,
    event_detail,
    event_record,
    events_with_occupancy,
    get_event,
    list_events,
    set_attendance_closed,
    update_event,
)
from event_service.models import Event, Registration, Status
from event_service.references import page_with_references, with_references
from event_service.registrations import (
    change_status,
    create_registration,
    find_registration_external,
    get_registration,
    history,
    list_registrations,
)
from event_service.schemas import (
    AttendanceChange,
    AttendanceHistoryRecord,
    Availability,
    EventCreate,
    EventImport,
    EventRecord,
    EventSnapshot,
    EventUpdate,
    HistoryRecord,
    ImportedEventRecord,
    ImportedRegistrationRecord,
    RegistrationCreate,
    RegistrationImport,
    RegistrationRecord,
    RegistrationWithReferences,
    UndoAttendance,
)

events = APIRouter(prefix="/api/v1/events", tags=["events"], dependencies=[Depends(organizer)])
registrations = APIRouter(
    prefix="/api/v1/registrations", tags=["registrations"], dependencies=[Depends(organizer)]
)
private = APIRouter(prefix="/internal", dependencies=[Depends(internal)], include_in_schema=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.database.sessions() as session:
        yield session


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


Db = Annotated[AsyncSession, Depends(get_db)]
Http = Annotated[httpx.AsyncClient, Depends(get_http)]
Config = Annotated[Settings, Depends(get_settings)]
Organizer = Annotated[str, Depends(organizer)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
ImportKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=150)]


@events.get("", response_model=Page[EventRecord])
async def event_list(
    db: Db,
    q: Annotated[str | None, Query(max_length=300)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[EventRecord]:
    return await list_events(db, q, limit, offset)


@events.post("", response_model=EventRecord, status_code=201)
async def event_create(data: EventCreate, db: Db) -> EventRecord:
    row, _, _ = await create_event(db, data)
    return row


@events.get("/{event_id}", response_model=EventRecord)
async def event_get(event_id: UUID, db: Db) -> EventRecord:
    return await event_detail(db, event_id)


@events.patch("/{event_id}", response_model=EventRecord)
async def event_edit(event_id: UUID, data: EventUpdate, db: Db) -> EventRecord:
    return await update_event(db, event_id, data)


@events.get("/{event_id}/availability", response_model=Availability)
async def availability(event_id: UUID, db: Db) -> Availability:
    return await event_availability(db, event_id)


@events.post("/{event_id}/attendance/close", response_model=EventRecord)
async def event_attendance_close(
    event_id: UUID, db: Db, actor: Organizer, data: AttendanceChange | None = None
) -> EventRecord:
    return await set_attendance_closed(
        db, event_id, closed=True, actor=actor, reason=data.reason if data else None
    )


@events.post("/{event_id}/attendance/reopen", response_model=EventRecord)
async def event_attendance_reopen(
    event_id: UUID, db: Db, actor: Organizer, data: AttendanceChange | None = None
) -> EventRecord:
    return await set_attendance_closed(
        db, event_id, closed=False, actor=actor, reason=data.reason if data else None
    )


@events.get("/{event_id}/attendance/history", response_model=list[AttendanceHistoryRecord])
async def event_attendance_history(event_id: UUID, db: Db) -> list[AttendanceHistoryRecord]:
    return await attendance_history(db, event_id)


@events.get("/{event_id}/participants", response_model=Page[RegistrationWithReferences])
async def event_participants(
    event_id: UUID,
    db: Db,
    config: Config,
    client: Http,
    status: Status | None = None,
    include_cancelled: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RegistrationWithReferences]:
    await get_event(db, event_id)
    page = await list_registrations(
        db, event_id, None, status, limit, offset, active_only=not include_cancelled
    )
    return await page_with_references(db, client, config, page)


@registrations.get("", response_model=Page[RegistrationWithReferences])
async def registration_list(
    db: Db,
    config: Config,
    client: Http,
    event_id: UUID | None = None,
    student_id: UUID | None = None,
    status: Status | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[RegistrationWithReferences]:
    page = await list_registrations(db, event_id, student_id, status, limit, offset)
    return await page_with_references(db, client, config, page)


@registrations.post("", response_model=RegistrationRecord, status_code=201)
async def registration_create(
    data: RegistrationCreate,
    db: Db,
    config: Config,
    client: Http,
    actor: Organizer,
) -> Registration:
    row, _ = await create_registration(
        db,
        data,
        client=client,
        student_url=config.student_url,
        internal_token=config.internal_token,
        actor=actor,
    )
    return row


@registrations.get("/{registration_id}", response_model=RegistrationWithReferences)
async def registration_get(
    registration_id: UUID, db: Db, config: Config, client: Http
) -> RegistrationWithReferences:
    record = RegistrationRecord.model_validate(await get_registration(db, registration_id))
    return (await with_references(db, client, config, [record]))[0]


@registrations.post("/{registration_id}/cancel", response_model=RegistrationRecord)
async def registration_cancel(registration_id: UUID, db: Db, actor: Organizer) -> Registration:
    return await change_status(db, registration_id, Status.CANCELLED, actor)


@registrations.post("/{registration_id}/attend", response_model=RegistrationRecord)
async def registration_attend(registration_id: UUID, db: Db, actor: Organizer) -> Registration:
    return await change_status(db, registration_id, Status.ATTENDED, actor)


@registrations.post("/{registration_id}/undo-attendance", response_model=RegistrationRecord)
async def registration_undo_attendance(
    registration_id: UUID, data: UndoAttendance, db: Db, actor: Organizer
) -> Registration:
    return await change_status(db, registration_id, Status.REGISTERED, actor, reason=data.reason)


@registrations.get("/{registration_id}/history", response_model=list[HistoryRecord])
async def registration_history(registration_id: UUID, db: Db) -> list[HistoryRecord]:
    return await history(db, registration_id)


@private.get("/events/snapshot", response_model=EventSnapshot)
async def snapshot(db: Db) -> EventSnapshot:
    # One repeatable-read view keeps the projected event and registration sets consistent
    # while a new event and its first registration are committed concurrently.
    async with db.begin():
        if db.bind.dialect.name == "postgresql":
            await db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        event_rows = await db.execute(events_with_occupancy().order_by(Event.id))
        registration_rows = await db.scalars(select(Registration).order_by(Registration.id))
        return EventSnapshot(
            events=[event_record(event, occupied) for event, occupied in event_rows],
            registrations=[RegistrationRecord.model_validate(row) for row in registration_rows],
        )


@private.get("/events/by-external/{external_id:path}", response_model=ImportedEventRecord)
async def external_event(external_id: str, db: Db) -> ImportedEventRecord:
    row = (
        await db.execute(events_with_occupancy().where(Event.external_id == external_id))
    ).one_or_none()
    if row is None:
        raise ApiError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
    event, occupied = row
    return ImportedEventRecord(
        **event_record(event, occupied).model_dump(),
        import_fingerprint=event.import_fingerprint,
    )


@private.get("/events/{event_id}/registrations", response_model=Page[ImportedRegistrationRecord])
async def internal_registrations(
    event_id: UUID,
    db: Db,
    status: Status | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[ImportedRegistrationRecord]:
    await get_event(db, event_id)
    return await list_registrations(
        db, event_id, None, status, limit, offset, record_type=ImportedRegistrationRecord
    )


@private.post("/events/import", response_model=EventRecord, status_code=201)
async def import_event(
    data: EventImport,
    response: Response,
    db: Db,
    import_key: ImportKey = None,
) -> EventRecord:
    row, created, saved_key = await create_event(db, data, imported=True, import_key=import_key)
    if not created:
        response.status_code = 200
        if import_key is not None and saved_key == import_key:
            response.headers["X-Import-Recovered"] = "1"
    return row


@private.get(
    "/registrations/by-external/{external_id:path}", response_model=ImportedRegistrationRecord
)
async def external_registration(external_id: str, db: Db) -> Registration:
    row = await find_registration_external(db, external_id)
    if row is None:
        raise ApiError(404, "REGISTRATION_NOT_FOUND", "Регистрация не найдена")
    return row


@private.post("/registrations/import", response_model=RegistrationRecord, status_code=201)
async def import_registration(
    data: RegistrationImport,
    response: Response,
    db: Db,
    config: Config,
    client: Http,
    import_key: ImportKey = None,
) -> Registration:
    row, created = await create_registration(
        db,
        data,
        client=client,
        student_url=config.student_url,
        internal_token=config.internal_token,
        import_key=import_key,
    )
    if not created:
        response.status_code = 200
        if import_key is not None and row.import_key == import_key:
            response.headers["X-Import-Recovered"] = "1"
    return row
