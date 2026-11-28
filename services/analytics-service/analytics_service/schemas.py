from datetime import datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Envelope(BaseModel):
    id: UUID
    type: str
    version: int
    created_at: AwareDatetime
    payload: dict


class StudentState(BaseModel):
    id: UUID
    archived: bool
    updated_at: AwareDatetime


class EventState(BaseModel):
    id: UUID
    external_id: str | None
    title: str
    event_datetime: AwareDatetime
    location: str
    organizer: str
    capacity: int = Field(gt=0)
    attendance_closed_at: AwareDatetime | None = None
    updated_at: AwareDatetime


class RegistrationState(BaseModel):
    id: UUID
    external_id: str | None
    event_id: UUID
    student_id: UUID
    status: str = Field(pattern="^(REGISTERED|ATTENDED|CANCELLED)$")
    updated_at: AwareDatetime


class Dashboard(BaseModel):
    students: int
    events: int
    active_registrations: int
    attended: int
    cancelled: int


class EventReport(EventState):
    occupied_places: int
    available_places: int | None
    active_registrations: int
    attended: int
    cancelled: int
    occupancy_rate: float | None
    attendance_rate: float | None
    unconfirmed_attendance: int | None
    no_show: int | None = None
    history_at: AwareDatetime | None = None
    unknown_registrations: int | None = None


class Participant(RegistrationState):
    full_name: str | None = None
    group_name: str | None = None


class EventDetail(EventReport):
    participants: list[Participant]
    unconfirmed_participants: list[Participant]
    no_show_participants: list[Participant]


class Export(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID | None
    as_of: datetime
    history_at: datetime | None
    status: str
    created_at: datetime
    finished_at: datetime | None
