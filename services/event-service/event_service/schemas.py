from datetime import UTC, datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from event_service.models import AttendanceAction, Status

ExternalId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=100),
]
EventText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=300),
]
Capacity = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


def to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


DateTime = Annotated[AwareDatetime, AfterValidator(to_utc)]


class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: ExternalId | None = None
    title: EventText
    event_datetime: DateTime
    location: EventText
    capacity: Capacity
    organizer: EventText


class EventImport(EventCreate):
    external_id: ExternalId


class EventUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: EventText | None = None
    event_datetime: DateTime | None = None
    location: EventText | None = None
    capacity: Capacity | None = None
    organizer: EventText | None = None

    @model_validator(mode="after")
    def reject_null_fields(self) -> Self:
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Изменяемые поля не могут быть пустыми")
        return self


class Availability(BaseModel):
    event_id: UUID
    capacity: int
    occupied_places: int
    available_places: int


class EventRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    title: str
    event_datetime: datetime
    location: str
    capacity: int
    organizer: str
    created_at: datetime
    updated_at: datetime
    occupied_places: int
    available_places: int
    attendance_closed_at: datetime | None = None


class AttendanceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: EventText | None = None


class AttendanceHistoryRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    action: AttendanceAction
    changed_at: datetime
    actor: str
    reason: str | None


class UndoAttendance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: EventText


class RegistrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    student_id: UUID


class RegistrationImport(RegistrationCreate):
    external_id: ExternalId
    status: Status
    registered_at: DateTime | None = None
    cancelled_at: DateTime | None = None
    attended_at: DateTime | None = None

    @model_validator(mode="after")
    def dates_match_status(self) -> Self:
        if self.cancelled_at and self.status != Status.CANCELLED:
            raise ValueError("Дата отмены допустима только у отменённой регистрации")
        if self.attended_at and self.status != Status.ATTENDED:
            raise ValueError("Дата посещения допустима только у посещённой регистрации")
        if self.registered_at and any(
            operation is not None and operation < self.registered_at
            for operation in (self.cancelled_at, self.attended_at)
        ):
            raise ValueError("Дата изменения статуса не может предшествовать регистрации")
        return self


class RegistrationRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    event_id: UUID
    student_id: UUID
    status: Status
    created_at: datetime
    updated_at: datetime
    registered_at: datetime | None
    cancelled_at: datetime | None
    attended_at: datetime | None


class StudentReference(BaseModel):
    id: UUID
    external_id: str | None = None
    full_name: str
    group_name: str


class EventReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    title: str


class RegistrationWithReferences(RegistrationRecord):
    student: StudentReference | None
    event: EventReference | None


class HistoryRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    registration_id: UUID
    previous_status: Status | None
    new_status: Status
    changed_at: datetime
    actor: str
    reason: str | None


class EventSnapshot(BaseModel):
    events: list[EventRecord]
    registrations: list[RegistrationRecord]


class ImportedEventRecord(EventRecord):
    import_fingerprint: str | None


class ImportedRegistrationRecord(RegistrationRecord):
    import_fingerprint: str | None
