from uuid import UUID

import httpx
from club.identifiers import allocate_identifier
from club.outbox import emit
from club.web import ApiError, Page
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from event_service.events import (
    ensure_attendance_open,
    ensure_event_started,
    get_event,
    import_fingerprint,
    occupied_places,
)
from event_service.models import ACTIVE_STATUSES, Registration, RegistrationHistory, Status, utc_now
from event_service.schemas import (
    HistoryRecord,
    RegistrationCreate,
    RegistrationImport,
    RegistrationRecord,
)


async def ensure_student(
    client: httpx.AsyncClient,
    student_url: str,
    internal_token: str,
    student_id: UUID,
    *,
    allow_archived: bool,
) -> None:
    try:
        response = await client.get(
            f"{student_url.rstrip('/')}/internal/students/{student_id}",
            headers={"X-Internal-Token": internal_token},
        )
        if response.status_code == 404:
            raise ApiError(404, "STUDENT_NOT_FOUND", "Студент не найден")
        response.raise_for_status()
        student = response.json()
        if (
            not isinstance(student, dict)
            or student.get("id") != str(student_id)
            or not isinstance(student.get("archived"), bool)
        ):
            raise ValueError("Invalid Student Service response")
    except (httpx.HTTPError, ValueError) as exc:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Сервис студентов временно недоступен") from exc
    if student["archived"] and not allow_archived:
        raise ApiError(409, "STUDENT_ARCHIVED", "Студент находится в архиве")


async def get_registration(
    session: AsyncSession, registration_id: UUID, *, lock: bool = False
) -> Registration:
    registration = await session.get(Registration, registration_id, with_for_update=lock)
    if registration is None:
        raise ApiError(404, "REGISTRATION_NOT_FOUND", "Регистрация не найдена")
    return registration


async def list_registrations(
    session: AsyncSession,
    event_id: UUID | None,
    student_id: UUID | None,
    status: Status | None,
    limit: int,
    offset: int,
    *,
    record_type: type[RegistrationRecord] = RegistrationRecord,
    active_only: bool = False,
) -> Page:
    filters = []
    if event_id is not None:
        filters.append(Registration.event_id == event_id)
    if student_id is not None:
        filters.append(Registration.student_id == student_id)
    if status is not None:
        filters.append(Registration.status == status)
    elif active_only:
        filters.append(Registration.status.in_(ACTIVE_STATUSES))
    total = await session.scalar(select(func.count()).select_from(Registration).where(*filters))
    rows = await session.scalars(
        select(Registration)
        .where(*filters)
        .order_by(Registration.created_at, Registration.id)
        .offset(offset)
        .limit(limit)
    )
    return Page[record_type](
        items=[record_type.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def find_registration_external(
    session: AsyncSession, external_id: str
) -> Registration | None:
    return await session.scalar(select(Registration).where(Registration.external_id == external_id))


def _check_replay(existing: Registration, fingerprint: str) -> tuple[Registration, bool]:
    if existing.import_fingerprint == fingerprint:
        return existing, False
    raise ApiError(
        409,
        "EXTERNAL_ID_CONFLICT",
        "Регистрация с таким исходным идентификатором уже существует",
        {"conflicting_external_id": existing.external_id},
    )


async def create_registration(
    session: AsyncSession,
    data: RegistrationCreate,
    *,
    client: httpx.AsyncClient,
    student_url: str,
    internal_token: str,
    actor: str = "import",
    import_key: str | None = None,
) -> tuple[Registration, bool]:
    imported = isinstance(data, RegistrationImport)
    fingerprint = import_fingerprint(data) if imported else None
    if imported:
        async with session.begin():
            existing = await find_registration_external(session, data.external_id)
            if existing is not None:
                return _check_replay(existing, fingerprint)

    await ensure_student(
        client, student_url, internal_token, data.student_id, allow_archived=imported
    )
    fields = data.model_dump()
    if not imported:
        fields.update(status=Status.REGISTERED, registered_at=utc_now())
    registration = Registration(**fields, import_fingerprint=fingerprint, import_key=import_key)
    try:
        async with session.begin():
            event = await get_event(session, registration.event_id, lock=True)
            if imported:
                existing = await find_registration_external(session, data.external_id)
                if existing is not None:
                    return _check_replay(existing, fingerprint)
            ensure_attendance_open(event)
            if registration.status in ACTIVE_STATUSES:
                duplicate = await session.scalar(
                    select(Registration).where(
                        Registration.event_id == event.id,
                        Registration.student_id == registration.student_id,
                        Registration.status.in_(ACTIVE_STATUSES),
                    )
                )
                if duplicate is not None:
                    raise ApiError(
                        409,
                        "DUPLICATE_REGISTRATION",
                        "Студент уже зарегистрирован на это мероприятие",
                        {
                            "conflicting_external_id": duplicate.external_id,
                            "conflicting_id": str(duplicate.id),
                        },
                    )
                if await occupied_places(session, event.id) >= event.capacity:
                    raise ApiError(409, "EVENT_FULL", "Свободных мест нет")
            registration.external_id = await allocate_identifier(
                session, "РЕГ-", registration.external_id
            )
            session.add(registration)
            await session.flush()
            if not imported:
                session.add(
                    RegistrationHistory(
                        registration_id=registration.id,
                        previous_status=None,
                        new_status=Status.REGISTERED,
                        changed_at=registration.registered_at,
                        actor=actor,
                    )
                )
            record = RegistrationRecord.model_validate(registration)
            emit(
                session,
                "registration.created",
                {**record.model_dump(mode="json"), "source_imported": imported},
            )
    except IntegrityError:
        if imported:
            existing = await find_registration_external(session, data.external_id)
            if existing is not None:
                return _check_replay(existing, fingerprint)
        raise
    return registration, True


def check_transition(current: Status, target: Status) -> bool:
    """Return whether to write a transition, or reject an unsupported change."""
    if current == target:
        return False
    if (current, target) in (
        (Status.REGISTERED, Status.ATTENDED),
        (Status.REGISTERED, Status.CANCELLED),
        (Status.ATTENDED, Status.REGISTERED),
    ):
        return True
    raise ApiError(409, "INVALID_STATUS_TRANSITION", "Недопустимое изменение статуса регистрации")


async def change_status(
    session: AsyncSession,
    registration_id: UUID,
    target: Status,
    actor: str,
    *,
    reason: str | None = None,
) -> Registration:
    async with session.begin():
        event_id = await session.scalar(
            select(Registration.event_id).where(Registration.id == registration_id)
        )
        if event_id is None:
            raise ApiError(404, "REGISTRATION_NOT_FOUND", "Регистрация не найдена")
        event = await get_event(session, event_id, lock=True)
        registration = await get_registration(session, registration_id, lock=True)
        if not check_transition(registration.status, target):
            return registration

        ensure_attendance_open(event)
        now = utc_now()
        if target == Status.ATTENDED:
            ensure_event_started(event, now)
        session.add(
            RegistrationHistory(
                registration_id=registration.id,
                previous_status=registration.status,
                new_status=target,
                changed_at=now,
                actor=actor,
                reason=reason,
            )
        )
        registration.status = target
        registration.updated_at = now
        if target == Status.CANCELLED:
            registration.cancelled_at = now
            event_type = "registration.cancelled"
        elif target == Status.ATTENDED:
            registration.attended_at = now
            event_type = "registration.attended"
        else:
            registration.attended_at = None
            event_type = "registration.attendance_corrected"
        emit(
            session,
            event_type,
            RegistrationRecord.model_validate(registration).model_dump(mode="json"),
        )
    return registration


async def history(session: AsyncSession, registration_id: UUID) -> list[HistoryRecord]:
    await get_registration(session, registration_id)
    rows = await session.scalars(
        select(RegistrationHistory)
        .where(RegistrationHistory.registration_id == registration_id)
        .order_by(RegistrationHistory.changed_at, RegistrationHistory.id)
    )
    return [HistoryRecord.model_validate(row) for row in rows]
