from collections import defaultdict
from datetime import datetime
from uuid import UUID

from club.outbox import Outbox
from club.security import internal
from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import or_, select

from event_service.models import Status
from event_service.schemas import EventCreate, RegistrationRecord

history_router = APIRouter(
    prefix="/internal/events", dependencies=[Depends(internal)], include_in_schema=False
)


class EventVersion(EventCreate):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    updated_at: AwareDatetime
    attendance_closed_at: AwareDatetime | None = None


class HistoricalEvent(BaseModel):
    event: EventVersion
    registrations: list[RegistrationRecord]
    unknown_registrations: int


def source_state_at(
    initial: RegistrationRecord, at: datetime
) -> tuple[RegistrationRecord | None, bool]:
    """Recover a dated source status or flag a row whose state is uncertain."""
    registered = initial.registered_at
    if registered is not None and at < registered:
        return None, False

    status_time = {
        Status.REGISTERED: registered,
        Status.ATTENDED: initial.attended_at,
        Status.CANCELLED: initial.cancelled_at,
    }[initial.status]
    if status_time is not None and at >= status_time:
        return initial.model_copy(update={"updated_at": status_time}), False

    if registered is not None and status_time is not None:
        return initial.model_copy(
            update={
                "status": Status.REGISTERED,
                "updated_at": registered,
                "attended_at": None,
                "cancelled_at": None,
            }
        ), False
    return None, True


def historical_snapshot(rows, at: datetime) -> list[HistoricalEvent]:
    event_versions = defaultdict(list)
    registration_versions = defaultdict(list)
    original_states = {}
    for kind, payload in rows:
        if kind.startswith("event."):
            state = EventVersion.model_validate(payload)
            event_versions[state.id].append(state)
        else:
            state = RegistrationRecord.model_validate(payload)
            registration_versions[state.id].append((kind, state))
            if kind == "registration.created":
                original_states[state.id] = (
                    state,
                    payload.get("source_imported", state.external_id is not None),
                )

    snapshots = {}
    for event_id, versions in event_versions.items():
        if event := max(
            (state for state in versions if state.updated_at <= at),
            key=lambda state: state.updated_at,
            default=None,
        ):
            snapshots[event_id] = HistoricalEvent(
                event=event, registrations=[], unknown_registrations=0
            )

    for identifier, versions in registration_versions.items():
        initial, imported = original_states.get(identifier, (None, False))
        event_id = versions[0][1].event_id
        snapshot = snapshots.get(event_id)
        if snapshot is None:
            continue
        known = max(
            (
                state
                for kind, state in versions
                if state.updated_at <= at and (kind != "registration.created" or not imported)
            ),
            key=lambda state: state.updated_at,
            default=None,
        )
        unknown = initial is None and known is None
        if known is None and imported:
            known, unknown = source_state_at(initial, at)
            source_operation_at = {
                Status.REGISTERED: initial.registered_at,
                Status.ATTENDED: initial.attended_at,
                Status.CANCELLED: initial.cancelled_at,
            }[initial.status]
            if unknown and source_operation_at is None and initial.updated_at <= at:
                known = initial
                unknown = False
        if known is not None:
            snapshot.registrations.append(known)
        elif unknown:
            snapshot.unknown_registrations += 1

    return sorted(
        snapshots.values(), key=lambda snapshot: (snapshot.event.event_datetime, snapshot.event.id)
    )


@history_router.get("/history")
async def event_history(
    request: Request, at: AwareDatetime, event_id: UUID | None = None
) -> list[HistoricalEvent]:
    query = select(Outbox.type, Outbox.payload).where(
        Outbox.type.in_(
            (
                "event.created",
                "event.updated",
                "registration.created",
                "registration.attended",
                "registration.attendance_corrected",
                "registration.cancelled",
            )
        )
    )
    if event_id is not None:
        query = query.where(
            or_(
                Outbox.payload["event_id"].as_string() == str(event_id),
                Outbox.payload["id"].as_string() == str(event_id),
            )
        )
    async with request.app.state.database.sessions() as session:
        rows = (await session.execute(query)).all()
    return historical_snapshot(rows, at)
