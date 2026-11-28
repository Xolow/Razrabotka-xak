import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from celery import Celery
from club.db import Database
from club.web import ApiError
from kombu import Exchange, Queue
from kombu.exceptions import KombuError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from analytics_service.config import settings
from analytics_service.historical import historical_detail, historical_list
from analytics_service.models import ExportJob
from analytics_service.reports import event_detail, from_row, report_query, workbook

logger = logging.getLogger(__name__)
QUEUE = "studentclub.exports"
TASK = "studentclub.analytics.export"

celery_app = Celery(
    "studentclub.analytics", broker=settings.rabbitmq_url, backend=settings.redis_url
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    task_default_queue=QUEUE,
    task_default_routing_key=QUEUE,
    task_queues=[
        Queue(QUEUE, Exchange(QUEUE, type="direct", durable=True), routing_key=QUEUE, durable=True)
    ],
    broker_transport_options={"confirm_publish": True},
    broker_connection_timeout=4,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=100,
    task_time_limit=120,
)


async def generate(
    database: Database,
    as_of: datetime,
    event_id: UUID | None,
    *,
    history_at: datetime | None = None,
) -> bytes:
    if history_at is not None:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            if event_id:
                detail = await historical_detail(settings, client, history_at, event_id)
                return await asyncio.to_thread(workbook, [detail], settings.club_timezone, detail)
            reports = await historical_list(settings, client, history_at)
        return await asyncio.to_thread(workbook, reports, settings.club_timezone)
    if event_id:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            event = await event_detail(database, settings, client, event_id, as_of)
        return await asyncio.to_thread(workbook, [event], settings.club_timezone, event)
    async with database.sessions() as session:
        reports = [from_row(row, as_of) for row in await session.execute(report_query())]
    reports.sort(key=lambda row: (row.event_datetime, row.id))
    return await asyncio.to_thread(workbook, reports, settings.club_timezone)


async def process(job_id: UUID) -> None:
    database = Database(settings.database_url)
    try:
        async with database.sessions.begin() as session:
            job = await session.get(ExportJob, job_id, with_for_update=True)
            if job is None or job.status != "pending":
                return
            try:
                job.file = await generate(
                    database, job.as_of, job.event_id, history_at=job.history_at
                )
            except ApiError as error:
                job.attempts += 1
                if error.status >= 500 and job.attempts < 4:
                    job.dispatch_after = datetime.now(UTC) + timedelta(seconds=2**job.attempts)
                    return
                job.status = "failed"
            else:
                job.status = "completed"
            job.finished_at = datetime.now(UTC)
    finally:
        await database.engine.dispose()


@celery_app.task(name=TASK)
def export_task(job_id: str) -> None:
    asyncio.run(process(UUID(job_id)))


async def dispatch_exports(database: Database) -> None:
    cooldown = 1
    while True:
        try:
            async with database.sessions.begin() as session:
                job = await session.scalar(
                    select(ExportJob)
                    .where(
                        ExportJob.status == "pending",
                        ExportJob.dispatch_after <= func.now(),
                    )
                    .order_by(ExportJob.dispatch_after, ExportJob.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if job:
                    await asyncio.to_thread(
                        celery_app.send_task, TASK, args=[str(job.id)], retry=False
                    )
                    job.dispatch_after = datetime.now(UTC) + timedelta(minutes=3)
            cooldown = 1
            if job is not None:
                continue
        except (KombuError, SQLAlchemyError, OSError, TimeoutError) as error:
            logger.warning("Report dispatch unavailable: %s", type(error).__name__)
            cooldown = min(30, cooldown * 2)
        await asyncio.sleep(cooldown)
