import logging
from uuid import UUID

import httpx
from club.config import Settings
from club.web import Page
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from event_service.models import Event
from event_service.schemas import (
    EventReference,
    RegistrationRecord,
    RegistrationWithReferences,
    StudentReference,
)

logger = logging.getLogger(__name__)


class Students(BaseModel):
    students: list[StudentReference]


async def student_references(
    client: httpx.AsyncClient, config: Settings, ids: set[UUID]
) -> dict[UUID, StudentReference]:
    try:
        response = await client.post(
            f"{config.student_url.rstrip('/')}/internal/students/query",
            json={"ids": [str(identifier) for identifier in sorted(ids)]},
            headers={"X-Internal-Token": config.internal_token},
        )
        entries = Students.model_validate_json(response.raise_for_status().content)
        return {student.id: student for student in entries.students}
    except (httpx.HTTPError, ValidationError) as error:
        logger.warning("Student references unavailable: %s", type(error).__name__)
        return {}


async def with_references(
    db: AsyncSession,
    client: httpx.AsyncClient,
    config: Settings,
    records: list[RegistrationRecord],
) -> list[RegistrationWithReferences]:
    if not records:
        return []
    event_ids = {record.event_id for record in records}
    event_rows = await db.scalars(select(Event).where(Event.id.in_(event_ids)))
    events = {event.id: EventReference.model_validate(event) for event in event_rows}
    students = await student_references(client, config, {record.student_id for record in records})
    return [
        RegistrationWithReferences(
            **record.model_dump(),
            student=students.get(record.student_id),
            event=events.get(record.event_id),
        )
        for record in records
    ]


async def page_with_references(
    db: AsyncSession, client: httpx.AsyncClient, config: Settings, page: Page[RegistrationRecord]
) -> Page[RegistrationWithReferences]:
    return Page[RegistrationWithReferences](
        items=await with_references(db, client, config, page.items),
        total=page.total,
        offset=page.offset,
        limit=page.limit,
    )
