from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from .workbook import FileType


class Job(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    file_type: FileType
    status: Literal["pending", "running", "completed", "failed"]
    total_rows: int
    processed_rows: int
    imported_rows: int
    duplicate_rows: int
    error_count: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    failure_reason: str | None


class RowError(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row_number: int
    external_id: str | None
    code: str
    message: str
    conflicting_external_id: str | None


class PreviewRow(BaseModel):
    row_number: int
    external_id: str | None
    status: Literal["valid", "duplicate", "error"]
    values: dict[str, str | int] | None


class PreviewSummary(BaseModel):
    file_type: FileType
    total_rows: int
    valid_rows: int
    duplicate_rows: int
    error_count: int
    errors: list[RowError]
    rows: list[PreviewRow]
