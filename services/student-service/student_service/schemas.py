from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ExternalId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=100),
]
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=300),
]
Group = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=100),
]
Contact = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$", min_length=1, max_length=500),
]


class StudentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: ExternalId | None = None
    full_name: Name
    group_name: Group
    contact: Contact


class StudentImport(StudentCreate):
    external_id: ExternalId


class StudentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Name | None = None
    group_name: Group | None = None
    contact: Contact | None = None
    archived: bool | None = None

    @model_validator(mode="after")
    def reject_null_fields(self) -> Self:
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Изменяемые поля не могут быть пустыми")
        return self


class StudentRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    full_name: str
    group_name: str
    contact: str
    archived: bool
    created_at: datetime
    updated_at: datetime


class StudentSnapshotRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    archived: bool
    updated_at: datetime


class StudentSnapshot(BaseModel):
    students: list[StudentSnapshotRecord]


class ImportedStudentRecord(StudentRecord):
    import_fingerprint: str | None


class StudentLookup(BaseModel):
    ids: Annotated[list[UUID], Field(max_length=1000)]


class StudentIdentity(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    full_name: str
    group_name: str


class StudentLookupResult(BaseModel):
    students: list[StudentIdentity]
