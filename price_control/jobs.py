"""Import jobs: accept files, remember the outbox row, and read status."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from .files import Storage, StorageError
from .observation import ObservationPeriod
from .schemas import ImportJobResult, JobError
from .service import existing_batch, fingerprint, visible_batch_conditions
from .storage import Batch, ImportJob, ImportOutbox

ACTIVE = frozenset({"queued", "running"})


class JobRejected(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def job_result(job: ImportJob) -> ImportJobResult:
    error = None
    if job.status == "failed" and job.error_code:
        error = JobError(code=job.error_code, message=job.error_message or "Ошибка обработки")
    return ImportJobResult(
        job_id=job.id,
        status=job.status,
        phase=job.phase,
        attempt=job.attempt,
        batch_id=job.batch_id,
        created_at=job.created_at,
        updated_at=job.updated_at,
        error=error,
    )


def http_status(job: ImportJob) -> int:
    return 202 if job.status in ACTIVE else 200


async def accept_import(
    session: AsyncSession,
    storage: Storage,
    *,
    sources: dict[str, tuple[str, bytes]],
    timezone: str,
    as_of: datetime | None,
    print_delay_minutes: int,
    trace_context: dict | None,
    period: ObservationPeriod | None = None,
) -> tuple[ImportJob, int]:
    cutoff = as_of.astimezone(UTC) if as_of is not None else None
    key = fingerprint(sources, timezone, cutoff, print_delay_minutes, period)
    existing = await session.scalar(select(ImportJob).where(ImportJob.fingerprint == key))
    if existing is not None:
        return existing, http_status(existing)

    batch = await existing_batch(session, key)
    now = datetime.now(UTC)
    if batch is not None:
        job = ImportJob(
            id=uuid4(),
            fingerprint=key,
            status="succeeded",
            phase="completed",
            attempt=0,
            batch_id=batch.id,
            delivery_generation=0,
            next_run_at=now,
            as_of=cutoff,
            print_delay_minutes=print_delay_minutes,
            timezone=timezone,
            manifest={"observation_period": period.payload()} if period else {},
            trace_context=trace_context or None,
            created_at=now,
            updated_at=now,
        )
        session.add(job)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            winner = await session.scalar(select(ImportJob).where(ImportJob.fingerprint == key))
            if winner is None:
                raise JobRejected(503, "Не удалось сохранить задание.") from None
            return winner, http_status(winner)
        return job, 200

    job_id = uuid4()
    try:
        manifest = storage.save_raw(job_id, sources)
        if period is not None:
            manifest["observation_period"] = period.payload()
    except (OSError, StorageError, ValueError) as exc:
        raise JobRejected(503, "Не удалось сохранить файлы загрузки.") from exc

    job = ImportJob(
        id=job_id,
        fingerprint=key,
        status="queued",
        phase="queued",
        attempt=0,
        delivery_generation=1,
        next_run_at=now,
        as_of=cutoff,
        print_delay_minutes=print_delay_minutes,
        timezone=timezone,
        manifest=manifest,
        trace_context=trace_context or None,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    session.add(ImportOutbox(job_id=job_id, generation=1, created_at=now))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        storage.delete_tree(f"raw/{job_id}")
        winner = await session.scalar(select(ImportJob).where(ImportJob.fingerprint == key))
        if winner is None:
            raise JobRejected(503, "Не удалось сохранить задание.") from None
        return winner, http_status(winner)
    except SQLAlchemyError:
        await session.rollback()
        storage.delete_tree(f"raw/{job_id}")
        raise JobRejected(503, "Не удалось сохранить задание.") from None
    return job, 202


async def read_job(session: AsyncSession, job_id: UUID) -> ImportJob | None:
    return await session.scalar(select(ImportJob).where(ImportJob.id == job_id, _visible_job()))


def _visible_job():
    visible_batch = select(Batch.id).where(
        Batch.id == ImportJob.batch_id, *visible_batch_conditions()
    )
    return or_(ImportJob.batch_id.is_(None), visible_batch.exists())


async def list_jobs(session: AsyncSession, offset: int, limit: int) -> dict:
    statement = select(ImportJob).where(_visible_job())
    items = list(
        await session.scalars(
            statement.order_by(ImportJob.created_at.desc(), ImportJob.id).offset(offset).limit(limit)
        )
    )
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    return {
        "items": [job_result(item) for item in items],
        "total": total,
        "offset": offset,
        "limit": limit,
    }
