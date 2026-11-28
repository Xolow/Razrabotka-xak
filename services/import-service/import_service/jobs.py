import asyncio
import logging
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from club.db import Database
from club.outbox import emit
from kombu.exceptions import KombuError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from .celery_app import TASK_NAME, celery_app
from .config import DISPATCH_LEASE, DISPATCH_LIMIT, QUEUE, settings
from .models import ImportError, ImportJob
from .processing import SourceAPI, payload_for
from .storage import source_path
from .workbook import InvalidWorkbook, read_workbook

logger = logging.getLogger(__name__)
MAX_PUBLISH_ERRORS = 8
TERMINAL = {"completed", "failed"}


def finish(session, job: ImportJob, status: str, reason: str | None = None) -> None:
    job.status = status
    job.finished_at = datetime.now(UTC)
    job.failure_reason = reason
    emit(
        session,
        f"import.{status}",
        {
            "id": str(job.id),
            "file_type": job.file_type,
            "total_rows": job.total_rows,
            "processed_rows": job.processed_rows,
            "imported_rows": job.imported_rows,
            "duplicate_rows": job.duplicate_rows,
            "error_count": job.error_count,
        },
    )


def publish(job_id: UUID) -> None:
    celery_app.send_task(
        TASK_NAME,
        args=[str(job_id)],
        queue=QUEUE,
        retry=False,
        confirm_timeout=settings.request_timeout,
    )


async def dispatch_next(database: Database) -> bool:
    async with database.sessions.begin() as session:
        job = await session.scalar(
            select(ImportJob)
            .where(
                ImportJob.status.in_(("pending", "running")), ImportJob.dispatch_after <= func.now()
            )
            .order_by(ImportJob.dispatch_after, ImportJob.created_at, ImportJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return False
        now = datetime.now(UTC)
        try:
            await asyncio.to_thread(publish, job.id)
        except (KombuError, OSError, RuntimeError, TimeoutError):
            job.publish_errors += 1
            if job.publish_errors >= MAX_PUBLISH_ERRORS:
                finish(session, job, "failed", "Очередь импорта недоступна")
            else:
                job.dispatch_after = now + timedelta(seconds=min(60, 2**job.publish_errors))
        else:
            job.publish_errors = 0
            job.dispatch_after = now + DISPATCH_LEASE
        return True


async def dispatch_jobs(database: Database) -> None:
    while True:
        try:
            for _ in range(DISPATCH_LIMIT):
                if not await dispatch_next(database):
                    break
        except SQLAlchemyError:
            logger.error("Failed to dispatch an import job")
        await asyncio.sleep(1)


async def _run_job(sessions, job_id: UUID, path) -> str:
    async with sessions.begin() as session:
        job = await session.get(ImportJob, job_id, with_for_update=True)
        if job is None:
            return "missing"
        if job.status in TERMINAL:
            return job.status
        now = datetime.now(UTC)
        job.status = "running"
        job.started_at = job.started_at or now
        job.dispatch_after = now + DISPATCH_LEASE
    try:
        rows = read_workbook(path, job.file_type, ZoneInfo(settings.club_timezone))
        if len(rows) != job.total_rows:
            raise InvalidWorkbook("Исходный файл изменился после загрузки")
    except (FileNotFoundError, InvalidWorkbook):
        async with sessions.begin() as session:
            job = await session.get(ImportJob, job_id, with_for_update=True)
            finish(session, job, "failed", "Исходный файл недоступен или повреждён")
        return "failed"
    async with httpx.AsyncClient(
        timeout=settings.request_timeout, headers={"X-Internal-Token": settings.internal_token}
    ) as http:
        api = SourceAPI(http, settings.student_url, settings.event_url)
        for row in rows[job.processed_rows :]:
            data, result = await payload_for(api, job.file_type, row)
            if result is None:
                result = await api.import_row(job.file_type, row, data, job.id)
            async with sessions.begin() as session:
                job = await session.get(ImportJob, job_id, with_for_update=True)
                if job.status != "running":
                    return job.status
                if result.issue is not None:
                    session.add(ImportError(job_id=job.id, **asdict(result.issue)))
                    job.error_count += 1
                elif result.status == "duplicate":
                    job.duplicate_rows += 1
                else:
                    job.imported_rows += 1
                job.processed_rows += 1
                job.dispatch_after = datetime.now(UTC) + DISPATCH_LEASE
    async with sessions.begin() as session:
        job = await session.get(ImportJob, job_id, with_for_update=True)
        if job.status != "running":
            return job.status
        finish(session, job, "completed")
    return "completed"


async def run_job(job_id: UUID) -> str:
    database = Database(settings.database_url)
    path = source_path(settings.import_dir, job_id)
    try:
        async with database.engine.connect() as connection:
            parameters = {"job": str(job_id)}
            locked = await connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:job, 0))"), parameters
            )
            await connection.commit()
            if not locked:
                return "already-running"
            try:
                sessions = async_sessionmaker(connection, expire_on_commit=False)
                status = await _run_job(sessions, job_id, path)
                if status == "completed":
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logger.warning("Unable to remove completed import workbook %s", job_id)
                return status
            finally:
                if connection.in_transaction():
                    await connection.rollback()
                if not connection.invalidated:
                    await connection.execute(
                        text("SELECT pg_advisory_unlock(hashtextextended(:job, 0))"), parameters
                    )
                    await connection.commit()
    finally:
        await database.engine.dispose()


async def fail_job(job_id: UUID, reason: str) -> None:
    database = Database(settings.database_url)
    try:
        async with database.sessions.begin() as session:
            job = await session.get(ImportJob, job_id, with_for_update=True)
            if job is not None and job.status not in TERMINAL:
                finish(session, job, "failed", reason)
    finally:
        await database.engine.dispose()
