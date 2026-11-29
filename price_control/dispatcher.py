"""Move committed outbox rows to RabbitMQ and restore expired leases."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import timedelta
from pathlib import Path

from kombu import Queue
from sqlalchemy import or_, select, text

from .celery_app import celery_app
from .observability import setup_telemetry, tracer
from .settings import (
    database_url,
    dispatch_interval_seconds,
    max_attempts,
    publish_lease_seconds,
    visibility_seconds,
)
from .storage import Database, ImportJob, ImportOutbox

logger = logging.getLogger(__name__)
READY = Path("/tmp/ready")


def publish_task(job_id: str, generation: int) -> None:
    queue = Queue("price_control", durable=True)
    with celery_app.connection() as connection:
        connection.ensure_connection(max_retries=1)
        bound = queue.bind(connection.default_channel)
        bound.declare()
        celery_app.send_task(
            "price_control.process_import",
            args=[job_id, generation],
            queue="price_control",
            retry=False,
            connection=connection,
        )


async def _clock(session):
    return await session.scalar(text("SELECT clock_timestamp()"))


async def publish_ready(database: Database) -> None:
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        rows = list(
            await session.scalars(
                select(ImportOutbox)
                .join(ImportJob, ImportJob.id == ImportOutbox.job_id)
                .where(
                    ImportOutbox.published_at.is_(None),
                    or_(ImportOutbox.lease_until.is_(None), ImportOutbox.lease_until < now),
                    ImportJob.status == "queued",
                    ImportJob.next_run_at <= now,
                    ImportJob.delivery_generation == ImportOutbox.generation,
                )
                .order_by(ImportOutbox.id)
                .limit(16)
                .with_for_update(skip_locked=True, of=ImportOutbox)
            )
        )
        leased = []
        until = now + timedelta(seconds=publish_lease_seconds())
        for row in rows:
            row.lease_until = until
            leased.append((str(row.job_id), row.generation, row.id))
    for job_id, generation, outbox_id in leased:
        try:
            with tracer().start_as_current_span("import.publish"):
                await asyncio.to_thread(publish_task, job_id, generation)
        except Exception:
            logger.exception("publish failed job=%s generation=%s", job_id, generation)
            continue
        async with database.sessions() as session, session.begin():
            row = await session.get(ImportOutbox, outbox_id)
            if row is not None and row.published_at is None:
                row.published_at = await _clock(session)


async def recover_processing(database: Database) -> None:
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        jobs = list(
            await session.scalars(
                select(ImportJob)
                .where(ImportJob.status == "running", ImportJob.lease_until < now)
                .limit(16)
                .with_for_update(skip_locked=True)
            )
        )
        for job in jobs:
            if job.attempt >= max_attempts():
                job.status = "failed"
                job.error_code = "attempts_exhausted"
                job.error_message = "Обработка не завершилась за отведённое число попыток."
                job.lease_until = None
                job.updated_at = now
                continue
            job.status = "queued"
            job.phase = "queued"
            job.delivery_generation += 1
            job.run_id = None
            job.lease_until = None
            job.next_run_at = now
            job.updated_at = now
            job.error_code = None
            job.error_message = None
            session.add(
                ImportOutbox(
                    job_id=job.id,
                    generation=job.delivery_generation,
                    created_at=now,
                )
            )


async def recover_deliveries(database: Database) -> None:
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        threshold = now - timedelta(seconds=visibility_seconds())
        rows = list(
            await session.scalars(
                select(ImportOutbox)
                .join(ImportJob, ImportJob.id == ImportOutbox.job_id)
                .where(
                    ImportOutbox.published_at.is_not(None),
                    ImportOutbox.published_at < threshold,
                    ImportJob.status == "queued",
                    ImportJob.delivery_generation == ImportOutbox.generation,
                    ImportJob.lease_until.is_(None),
                    ImportJob.next_run_at <= now,
                )
                .limit(16)
                .with_for_update(skip_locked=True, of=ImportOutbox)
            )
        )
        for row in rows:
            row.published_at = None
            row.lease_until = None


async def serve() -> None:
    database = Database(database_url())
    try:
        while True:
            try:
                async with database.sessions() as session:
                    await session.execute(text("SELECT 1"))
                READY.write_text("ok", encoding="ascii")
                await publish_ready(database)
                await recover_processing(database)
                await recover_deliveries(database)
            except Exception:
                logger.exception("dispatch cycle failed")
                READY.unlink(missing_ok=True)
            await asyncio.sleep(dispatch_interval_seconds())
    finally:
        await database.close()


def main() -> None:
    logging.basicConfig(level=os.getenv("PRICING_LOG_LEVEL", "INFO"))
    os.umask(0o027)
    setup_telemetry("price-control-dispatcher")
    READY.unlink(missing_ok=True)
    asyncio.run(serve())


if __name__ == "__main__":
    main()
