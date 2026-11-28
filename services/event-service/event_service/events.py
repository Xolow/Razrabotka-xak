from datetime import datetime
from hashlib import sha256
from json import dumps
from uuid import UUID

from club.identifiers import allocate_identifier
from club.outbox import emit
from club.web import ApiError, Page
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from event_service.models import (
    ACTIVE_STATUSES,
    AttendanceAction,
    AttendanceHistory,
    Event,
    Registration,
    utc_now,
)
from event_service.schemas import (
    AttendanceHistoryRecord,
    Availability,
    EventCreate,
    EventRecord,
    EventUpdate,
)


def import_fingerprint(data: BaseModel) -> str:
    canonical = dumps(
        data.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return sha256(canonical.encode()).hexdigest()


async def get_event(session: AsyncSession, event_id: UUID, *, lock: bool = False) -> Event:
    event = await session.get(Event, event_id, with_for_update=lock)
    if event is None:
        raise ApiError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
    return event


async def find_external_event(session: AsyncSession, external_id: str) -> Event | None:
    return await session.scalar(select(Event).where(Event.external_id == external_id))


async def occupied_places(session: AsyncSession, event_id: UUID) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(Registration)
        .where(
            Registration.event_id == event_id,
            Registration.status.in_(ACTIVE_STATUSES),
        )
    )


def event_record(event: Event, occupied: int) -> EventRecord:
    return EventRecord.model_validate(
        {**vars(event), "occupied_places": occupied, "available_places": event.capacity - occupied}
    )


def emit_event(session: AsyncSession, event_type: str, record: EventRecord) -> None:
    emit(
        session,
        event_type,
        record.model_dump(mode="json", exclude={"occupied_places", "available_places"}),
    )


def ensure_attendance_open(event: Event) -> None:
    if event.attendance_closed_at is not None:
        raise ApiError(409, "ATTENDANCE_CLOSED", "Учёт посещаемости закрыт")


def ensure_event_started(event: Event, now: datetime) -> None:
    if event.event_datetime > now:
        raise ApiError(409, "EVENT_NOT_STARTED", "Мероприятие ещё не началось")


def events_with_occupancy():
    occupancy = (
        select(func.count())
        .select_from(Registration)
        .where(Registration.event_id == Event.id, Registration.status.in_(ACTIVE_STATUSES))
        .correlate(Event)
        .scalar_subquery()
    )
    return select(Event, occupancy)


async def event_detail(session: AsyncSession, event_id: UUID) -> EventRecord:
    row = (await session.execute(events_with_occupancy().where(Event.id == event_id))).one_or_none()
    if row is None:
        raise ApiError(404, "EVENT_NOT_FOUND", "Мероприятие не найдено")
    return event_record(*row)


async def event_availability(session: AsyncSession, event_id: UUID) -> Availability:
    event = await event_detail(session, event_id)
    return Availability(
        event_id=event.id,
        capacity=event.capacity,
        occupied_places=event.occupied_places,
        available_places=event.available_places,
    )


async def list_events(
    session: AsyncSession, q: str | None, limit: int, offset: int
) -> Page[EventRecord]:
    filters = []
    if q and (term := q.strip()):
        filters.append(
            or_(
                Event.title.icontains(term, autoescape=True),
                Event.location.icontains(term, autoescape=True),
                Event.organizer.icontains(term, autoescape=True),
                Event.external_id.icontains(term, autoescape=True),
            )
        )
    total = await session.scalar(select(func.count()).select_from(Event).where(*filters))
    rows = await session.execute(
        events_with_occupancy()
        .where(*filters)
        .order_by(Event.event_datetime, Event.id)
        .offset(offset)
        .limit(limit)
    )
    return Page[EventRecord](
        items=[event_record(event, occupied) for event, occupied in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def create_event(
    session: AsyncSession,
    data: EventCreate,
    *,
    imported: bool = False,
    import_key: str | None = None,
) -> tuple[EventRecord, bool, str | None]:
    fingerprint = import_fingerprint(data) if imported else None
    event = Event(**data.model_dump(), import_fingerprint=fingerprint, import_key=import_key)
    try:
        async with session.begin():
            event.external_id = await allocate_identifier(session, "МП-", event.external_id)
            session.add(event)
            await session.flush()
            record = event_record(event, 0)
            emit_event(session, "event.created", record)
    except IntegrityError:
        existing = (
            await find_external_event(session, data.external_id) if data.external_id else None
        )
        if existing is None:
            raise
        if imported and existing.import_fingerprint == fingerprint:
            return await event_detail(session, existing.id), False, existing.import_key
        raise ApiError(
            409,
            "EXTERNAL_ID_CONFLICT",
            "Мероприятие с таким исходным идентификатором уже существует",
            {"conflicting_external_id": existing.external_id},
        ) from None
    return record, True, import_key


async def update_event(session: AsyncSession, event_id: UUID, data: EventUpdate) -> EventRecord:
    async with session.begin():
        event = await get_event(session, event_id, lock=True)
        occupied = await occupied_places(session, event.id)
        changes = {
            key: value
            for key, value in data.model_dump(exclude_unset=True).items()
            if getattr(event, key) != value
        }
        if "event_datetime" in changes:
            ensure_attendance_open(event)
        if changes.get("capacity", event.capacity) < occupied:
            raise ApiError(
                409,
                "CAPACITY_BELOW_OCCUPANCY",
                "Вместимость меньше количества действующих регистраций",
                {"occupied_places": occupied},
            )
        for key, value in changes.items():
            setattr(event, key, value)
        if changes:
            event.updated_at = utc_now()
        record = event_record(event, occupied)
        if changes:
            emit_event(session, "event.updated", record)
    return record


async def set_attendance_closed(
    session: AsyncSession,
    event_id: UUID,
    *,
    closed: bool,
    actor: str,
    reason: str | None,
) -> EventRecord:
    async with session.begin():
        event = await get_event(session, event_id, lock=True)
        occupied = await occupied_places(session, event.id)
        if (event.attendance_closed_at is not None) == closed:
            return event_record(event, occupied)

        now = utc_now()
        if closed:
            ensure_event_started(event, now)
        event.attendance_closed_at = now if closed else None
        event.updated_at = now
        session.add(
            AttendanceHistory(
                event_id=event.id,
                action=AttendanceAction.CLOSED if closed else AttendanceAction.REOPENED,
                changed_at=now,
                actor=actor,
                reason=reason,
            )
        )
        record = event_record(event, occupied)
        emit_event(session, "event.updated", record)
    return record


async def attendance_history(
    session: AsyncSession, event_id: UUID
) -> list[AttendanceHistoryRecord]:
    await get_event(session, event_id)
    rows = await session.scalars(
        select(AttendanceHistory)
        .where(AttendanceHistory.event_id == event_id)
        .order_by(AttendanceHistory.changed_at, AttendanceHistory.id)
    )
    return [AttendanceHistoryRecord.model_validate(row) for row in rows]
