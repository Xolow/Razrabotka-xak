import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import aio_pika
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from club.broker import declare_events, publish_event
from club.config import Settings
from club.db import Base, Database

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 12


class Outbox(Base):
    __tablename__ = "outbox_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    type: Mapped[str] = mapped_column(sa.String(100))
    version: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="1")
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default="0")
    last_attempt_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


def create_outbox_table() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("type", sa.String(100), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_outbox_pending",
        "outbox_events",
        ["next_attempt_at", "created_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )


def emit(session, event_type: str, payload: dict) -> None:
    session.add(Outbox(type=event_type, payload=payload))


async def dispatch_next(database: Database, exchange) -> bool:
    async with database.sessions.begin() as session:
        row = await session.scalar(
            sa.select(Outbox)
            .where(
                Outbox.published_at.is_(None),
                Outbox.attempts < MAX_ATTEMPTS,
                Outbox.next_attempt_at <= sa.func.now(),
            )
            .order_by(Outbox.next_attempt_at, Outbox.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        now = datetime.now(UTC)
        row.attempts += 1
        row.last_attempt_at = now
        try:
            confirmed = await publish_event(
                exchange,
                {
                    "id": str(row.id),
                    "type": row.type,
                    "version": row.version,
                    "created_at": row.created_at.isoformat(),
                    "payload": row.payload,
                },
            )
            if not confirmed:
                raise RuntimeError("RabbitMQ did not confirm publication")
        except (aio_pika.exceptions.AMQPException, OSError, RuntimeError, TimeoutError):
            row.next_attempt_at = now + timedelta(seconds=min(2**row.attempts, 60))
            logger.warning("Outbox publication failed for %s, attempt %s", row.id, row.attempts)
        else:
            row.published_at = now
        return True


async def run_outbox(settings: Settings, database: Database) -> None:
    backoff = 1
    while True:
        try:
            connection = await aio_pika.connect(settings.rabbitmq_url, timeout=5)
            async with connection:
                channel = await connection.channel(publisher_confirms=True)
                exchange, _ = await declare_events(channel)
                backoff = 1
                # aio-pika leaves is_closed false on a broker-initiated disconnect.
                while connection.connected.is_set() and not channel.is_closed:
                    if not await dispatch_next(database, exchange):
                        await asyncio.sleep(0.4)
        except (
            aio_pika.exceptions.AMQPException,
            OSError,
            RuntimeError,
            TimeoutError,
            sa.exc.SQLAlchemyError,
        ) as error:
            logger.warning("%s Outbox unavailable: %s", settings.service, type(error).__name__)
        await asyncio.sleep(backoff)
        backoff = min(2 * backoff, 30)
