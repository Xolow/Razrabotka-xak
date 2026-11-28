"""Operator-invoked, bounded recovery of exhausted events."""

import argparse
import asyncio
import logging
import re
from datetime import UTC, datetime
from uuid import UUID

import aio_pika
import sqlalchemy as sa
from pamqp.commands import Basic
from pydantic import ValidationError

from club.broker import DEAD_QUEUE, declare_events
from club.config import Settings
from club.db import Database
from club.outbox import MAX_ATTEMPTS, Outbox

logger = logging.getLogger(__name__)
MAX_REPLAY = 1000


async def reset_outbox(database: Database, event_id: UUID) -> bool:
    async with database.sessions.begin() as session:
        row = await session.scalar(sa.select(Outbox).where(Outbox.id == event_id).with_for_update())
        if row is None or row.published_at is not None or row.attempts < MAX_ATTEMPTS:
            return False
        row.attempts = 0
        row.last_attempt_at = None
        row.next_attempt_at = datetime.now(UTC)
        return True


def validate_message(message):
    # These schemas belong to the consumer, so this command runs in the analytics image.
    from analytics_service.schemas import Envelope, EventState, RegistrationState, StudentState

    envelope = Envelope.model_validate_json(message.body)
    if envelope.version != 1 or not re.fullmatch(
        r"(student|event|registration)\.[^.]+", envelope.type
    ):
        raise ValueError("unsupported event")
    if message.message_id and UUID(message.message_id) != envelope.id:
        raise ValueError("inconsistent event id")
    entity = envelope.type.split(".")[0]
    {"student": StudentState, "event": EventState, "registration": RegistrationState}[
        entity
    ].model_validate(envelope.payload)
    return envelope


async def replay_dead_letters(channel, limit: int) -> tuple[int, int]:
    if not 1 <= limit <= MAX_REPLAY:
        raise ValueError("limit out of range")
    events, _ = await declare_events(channel)
    queue = await channel.get_queue(DEAD_QUEUE, ensure=True)
    # Keep rejected messages unacked until the bounded pass ends so they cannot spin.
    pending = []
    replayed = 0
    try:
        for _ in range(limit):
            message = await queue.get(fail=False, timeout=5)
            if message is None:
                break
            pending.append(message)
            try:
                envelope = validate_message(message)
            except (ValidationError, ValueError, TypeError):
                continue
            confirmed = await events.publish(
                aio_pika.Message(
                    message.body,
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    message_id=str(envelope.id),
                ),
                routing_key=envelope.type,
                mandatory=True,
                timeout=5,
            )
            if not confirmed or isinstance(confirmed, (Basic.Nack, Basic.Reject)):
                raise RuntimeError("publication was not confirmed")
            await message.ack()
            pending.pop()
            replayed += 1
    finally:
        for message in pending:
            await message.nack(requeue=True)
    return replayed, len(pending)


async def run(args):
    settings = Settings(service="replay")
    if args.command == "outbox":
        database = Database(settings.database_url)
        try:
            if not await reset_outbox(database, args.id):
                logger.error("Event is absent, published, or not exhausted")
                return 1
        finally:
            await database.engine.dispose()
        logger.info("Exhausted event scheduled for retry: %s", args.id)
    else:
        connection = await aio_pika.connect(settings.rabbitmq_url, timeout=5)
        async with connection:
            channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
            replayed, skipped = await replay_dead_letters(channel, args.limit)
        logger.info("Dead-letter replay: %s published, %s incompatible", replayed, skipped)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    outbox = commands.add_parser("outbox")
    outbox.add_argument("--id", type=UUID, required=True)
    dead = commands.add_parser("dead-letter")
    dead.add_argument(
        "--limit", type=int, required=True, choices=range(1, MAX_REPLAY + 1), metavar="1..1000"
    )
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        return asyncio.run(run(parser.parse_args()))
    except (
        aio_pika.exceptions.AMQPException,
        sa.exc.SQLAlchemyError,
        OSError,
        RuntimeError,
        TimeoutError,
        ValueError,
    ) as error:
        logger.error("Replay failed: %s", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
