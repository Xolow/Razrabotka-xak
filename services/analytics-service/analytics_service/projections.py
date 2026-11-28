import asyncio
import logging

import aio_pika
import httpx
from club.broker import declare_events
from club.config import Settings
from club.db import Database
from club.web import ApiError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from analytics_service.models import (
    EventProjection,
    ProcessedEvent,
    RegistrationProjection,
    StudentProjection,
)
from analytics_service.schemas import Envelope, EventState, RegistrationState, StudentState

logger = logging.getLogger(__name__)
SOURCES = {
    "student": (StudentProjection, StudentState),
    "event": (EventProjection, EventState),
    "registration": (RegistrationProjection, RegistrationState),
}


async def upsert(session, entity: str, entries: list[dict]) -> None:
    model, schema = SOURCES[entity]
    for offset in range(0, len(entries), 500):
        rows = [schema.model_validate(item).model_dump() for item in entries[offset : offset + 500]]
        # Lock rows in the same order when two recovery commands overlap.
        rows.sort(key=lambda item: item["id"])
        stmt = insert(model).values(rows)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[model.id],
                set_={name: stmt.excluded[name] for name in rows[0] if name != "id"},
                where=stmt.excluded.updated_at >= model.updated_at,
            )
        )


async def apply(database: Database, envelope: Envelope) -> bool:
    if envelope.version != 1:
        raise ValueError("Unsupported event version")
    entity = envelope.type.partition(".")[0]
    async with database.sessions.begin() as session:
        inserted = await session.scalar(
            insert(ProcessedEvent)
            .values(id=envelope.id)
            .on_conflict_do_nothing()
            .returning(ProcessedEvent.id)
        )
        if inserted is None:
            return False
        await upsert(session, entity, [envelope.payload])
    return True


async def handle(database: Database, message) -> None:
    for attempt in range(4):
        try:
            await apply(database, Envelope.model_validate_json(message.body))
        except (KeyError, ValueError) as error:
            logger.warning(
                "Invalid analytic event %s: %s", message.message_id, type(error).__name__
            )
            break
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            logger.warning(
                "Analytic event %s attempt %s: %s",
                message.message_id,
                attempt + 1,
                type(error).__name__,
            )
            if attempt < 3:
                await asyncio.sleep(2**attempt)
        else:
            await message.ack()
            return
    await message.reject(requeue=False)


async def consume(settings: Settings, database: Database) -> None:
    backoff = 1
    while True:
        try:
            connection = await aio_pika.connect(settings.rabbitmq_url, timeout=5)
            async with connection:
                channel = await connection.channel()
                await channel.set_qos(prefetch_count=1)
                _, queue = await declare_events(channel)
                backoff = 1
                async with queue.iterator() as messages:
                    async for message in messages:
                        await handle(database, message)
        except (aio_pika.exceptions.AMQPException, OSError, RuntimeError, TimeoutError) as error:
            logger.warning("Analytics consumer not connected: %s", type(error).__name__)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 30)


async def rebuild(
    settings: Settings, database: Database, client: httpx.AsyncClient
) -> dict[str, int]:
    headers = {"X-Internal-Token": settings.internal_token}
    try:
        students, events = await asyncio.gather(
            client.get(f"{settings.student_url}/internal/students/snapshot", headers=headers),
            client.get(f"{settings.event_url}/internal/events/snapshot", headers=headers),
        )
        data = {**students.raise_for_status().json(), **events.raise_for_status().json()}
        async with database.sessions.begin() as session:
            for entity in SOURCES:
                await upsert(session, entity, data[entity + "s"])
        return {entity: len(items) for entity, items in data.items()}
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise ApiError(
            503, "SERVICE_UNAVAILABLE", "Исходные данные для перестроения недоступны"
        ) from error
