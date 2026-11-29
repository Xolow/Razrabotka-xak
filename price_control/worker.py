"""Celery worker: parse files, call analysis, and commit one batch."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

from celery.exceptions import Reject
from celery.signals import worker_process_init, worker_ready
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from .analysis_client import AnalysisCallError, analyze_reference
from .artifacts import ANALYSIS_SCHEMA, DATASET_SCHEMA, dump_dataset, dump_time, load_analysis
from .celery_app import celery_app
from .files import Storage
from .inputs import InputError
from .observability import attached_context, record_job, setup_telemetry, tracer
from .observation import make_period
from .service import (
    ObservationInputError,
    add_batch,
    existing_batch,
    fingerprint,
    prepare_dataset,
    resolve_upload_window,
)
from .settings import (
    analysis_target,
    database_url,
    grpc_deadline_seconds,
    lease_seconds,
    max_attempts,
    renew_seconds,
    retry_delay_seconds,
    storage_root,
)
from .storage import Database, ImportJob, ImportOutbox

logger = logging.getLogger(__name__)
READY = Path("/tmp/ready")


class LostLease(Exception):
    pass


class FatalJobError(Exception):
    def __init__(self, code: str, message: str, phase: str):
        self.code = code
        self.message = message
        self.phase = phase
        super().__init__(message)


class RetryableError(Exception):
    def __init__(self, code: str, message: str, phase: str):
        self.code = code
        self.message = message
        self.phase = phase
        super().__init__(message)


def invalid_input_message(error: InputError) -> str:
    if isinstance(error, ObservationInputError):
        return str(error)
    text_value = str(error).lower()
    if text_value.startswith("labels"):
        target = "файле ценников"
    elif text_value.startswith("cash_prices"):
        target = "файле кассовых цен"
    elif text_value.startswith("complaints"):
        target = "файле обращений"
    else:
        target = "одном из файлов"
    if "header" in text_value:
        return f"В {target} отсутствуют обязательные столбцы."
    if "limit" in text_value or "exceeds" in text_value:
        return f"В {target} превышено ограничение размера или числа строк."
    if "formula" in text_value:
        return f"В {target} есть формулы. Сохраните значения без формул."
    return f"Не удалось прочитать данные в {target}. Проверьте формат CSV или XLSX."


def _owns(job: ImportJob | None, run_id: str, now) -> bool:
    return bool(
        job is not None
        and job.status == "running"
        and str(job.run_id) == run_id
        and job.lease_until is not None
        and job.lease_until > now
    )


async def _clock(session):
    return await session.scalar(text("SELECT clock_timestamp()"))


async def claim(database: Database, job_id: str, generation: int):
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        job = await session.get(ImportJob, UUID(job_id), with_for_update=True)
        if job is None or job.status in {"succeeded", "failed"}:
            return None
        if job.delivery_generation != generation or job.status != "queued":
            return None
        if job.next_run_at and job.next_run_at > now:
            return None
        job.status = "running"
        job.phase = "parsing"
        job.attempt += 1
        job.run_id = uuid4()
        job.lease_until = now + timedelta(seconds=lease_seconds())
        job.updated_at = now
        job.error_code = None
        job.error_message = None
        await session.flush()
        return {
            "run_id": str(job.run_id),
            "attempt": job.attempt,
            "timezone": job.timezone,
            "as_of": job.as_of,
            "print_delay_minutes": job.print_delay_minutes,
            "manifest": dict(job.manifest or {}),
            "trace": dict(job.trace_context or {}),
        }


async def set_phase(database: Database, job_id: str, run_id: str, phase: str) -> None:
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        job = await session.get(ImportJob, UUID(job_id), with_for_update=True)
        if not _owns(job, run_id, now):
            raise LostLease
        job.phase = phase
        job.updated_at = now
        job.lease_until = now + timedelta(seconds=lease_seconds())


async def finish_failure(database, job_id, run_id, *, code, message, phase, retryable: bool):
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        job = await session.get(ImportJob, UUID(job_id), with_for_update=True)
        if not _owns(job, run_id, now):
            return
        if retryable and job.attempt < max_attempts():
            job.status = "queued"
            job.phase = "queued"
            job.delivery_generation += 1
            job.run_id = None
            job.lease_until = None
            job.next_run_at = now + timedelta(seconds=retry_delay_seconds())
            job.error_code = None
            job.error_message = None
            job.updated_at = now
            session.add(
                ImportOutbox(
                    job_id=job.id,
                    generation=job.delivery_generation,
                    created_at=now,
                )
            )
            record_job("retry")
            return
        job.status = "failed"
        job.phase = phase
        job.lease_until = None
        job.error_code = code
        job.error_message = message[:500]
        job.updated_at = now
        record_job("failed")


async def renew(database, job_id, run_id, stop: asyncio.Event, lost: asyncio.Event):
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=renew_seconds())
            return
        except TimeoutError:
            pass
        try:
            async with database.sessions() as session, session.begin():
                now = await _clock(session)
                job = await session.get(ImportJob, UUID(job_id), with_for_update=True)
                if not _owns(job, run_id, now):
                    lost.set()
                    return
                job.lease_until = now + timedelta(seconds=lease_seconds())
                job.updated_at = now
        except Exception:
            logger.exception("lease renew failed job=%s", job_id)
            lost.set()
            return


async def finalize(database, job_id, run_id, *, key, dataset, result, timezone, delay, manifest):
    async with database.sessions() as session, session.begin():
        now = await _clock(session)
        job = await session.get(ImportJob, UUID(job_id), with_for_update=True)
        if not _owns(job, run_id, now):
            raise LostLease
        try:
            async with session.begin_nested():
                batch = await add_batch(
                    session,
                    key=key,
                    dataset=dataset,
                    result=result,
                    timezone=timezone,
                    print_delay_minutes=delay,
                    uploaded_at=now,
                )
        except IntegrityError:
            batch = await existing_batch(session, key)
            if batch is None:
                raise
        job.batch_id = batch.id
        job.status = "succeeded"
        job.phase = "completed"
        job.lease_until = None
        job.updated_at = now
        job.manifest = manifest
        record_job("succeeded")


async def pipeline(database, storage: Storage, job_id: str, claimed: dict, lost: asyncio.Event):
    run_id = claimed["run_id"]
    attempt = claimed["attempt"]
    files = claimed["manifest"].get("files") or {}
    sources = {}
    try:
        for kind in ("labels", "cash_prices", "complaints"):
            item = files[kind]
            data = storage.read_checked(item["key"], item["sha256"], item["size"], "raw")
            sources[kind] = (item["filename"], data)
        recorded_period = claimed["manifest"].get("observation_period") or {}
        requested = make_period(recorded_period.get("start"), recorded_period.get("end"))
        try:
            period, cutoff = resolve_upload_window(
                sources, claimed["timezone"], claimed["as_of"], requested
            )
        except ValueError as exc:
            raise ObservationInputError(str(exc)) from exc
        dataset = prepare_dataset(sources, claimed["timezone"], cutoff, period)
    except InputError as exc:
        raise FatalJobError("invalid_input", invalid_input_message(exc), "parsing") from exc
    except (KeyError, ValueError, OSError) as exc:
        raise FatalJobError(
            "integrity", "Входные файлы повреждены. Загрузите набор снова.", "parsing"
        ) from exc

    if lost.is_set():
        raise LostLease
    normalized = dump_dataset(dataset)
    normalized_key = f"normalized/{job_id}/{run_id}/dataset.json"
    storage.write(normalized_key, normalized, "normalized")
    digest = hashlib.sha256(normalized).hexdigest()
    await set_phase(database, job_id, run_id, "analyzing")
    if lost.is_set():
        raise LostLease
    try:
        response = await asyncio.to_thread(
            analyze_reference,
            target=analysis_target(),
            job_id=job_id,
            run_id=run_id,
            attempt=attempt,
            key=normalized_key,
            digest=digest,
            size=len(normalized),
            as_of=cutoff,
            print_delay_minutes=claimed["print_delay_minutes"],
            timeout=grpc_deadline_seconds(),
        )
    except AnalysisCallError as exc:
        if exc.retryable:
            raise RetryableError("analysis_unavailable", exc.message, "analyzing") from exc
        raise FatalJobError("integrity", exc.message, "analyzing") from exc

    expected = f"results/{job_id}/{run_id}/analysis.json"
    result_ref = response.result
    if (
        response.job_id != job_id
        or response.run_id != run_id
        or response.attempt != attempt
        or result_ref.key != expected
        or result_ref.schema_version != ANALYSIS_SCHEMA
        or response.result_schema_version != ANALYSIS_SCHEMA
    ):
        raise FatalJobError(
            "integrity",
            "Результат расчёта не прошёл проверку. Загрузка не сохранена.",
            "analyzing",
        )
    await set_phase(database, job_id, run_id, "saving")
    if lost.is_set():
        raise LostLease
    try:
        raw = storage.read_checked(result_ref.key, result_ref.sha256, result_ref.size_bytes, "results")
        result = load_analysis(raw, job_id=job_id, run_id=run_id, attempt=attempt)
    except (OSError, ValueError) as exc:
        raise FatalJobError(
            "integrity",
            "Результат расчёта не прошёл проверку. Загрузка не сохранена.",
            "saving",
        ) from exc
    if len(result.findings) != response.check_count or dump_time(result.as_of) != response.as_of:
        raise FatalJobError(
            "integrity",
            "Результат расчёта не прошёл проверку. Загрузка не сохранена.",
            "saving",
        )
    key = fingerprint(
        sources,
        claimed["timezone"],
        cutoff,
        claimed["print_delay_minutes"],
        period,
    )
    manifest = dict(claimed["manifest"])
    if period is not None:
        manifest["observation_period"] = period.payload()
    manifest["normalized"] = {
        "key": normalized_key,
        "sha256": digest,
        "size": len(normalized),
        "schema_version": DATASET_SCHEMA,
    }
    manifest["result"] = {
        "key": result_ref.key,
        "sha256": result_ref.sha256,
        "size": result_ref.size_bytes,
        "schema_version": ANALYSIS_SCHEMA,
    }
    await finalize(
        database,
        job_id,
        run_id,
        key=key,
        dataset=dataset,
        result=result,
        timezone=claimed["timezone"],
        delay=claimed["print_delay_minutes"],
        manifest=manifest,
    )


async def handle(database: Database, storage: Storage, job_id: str, generation: int):
    try:
        claimed = await claim(database, job_id, generation)
    except OperationalError as exc:
        raise Reject("database unavailable", requeue=True) from exc
    if claimed is None:
        return
    stop = asyncio.Event()
    lost = asyncio.Event()
    renewal = asyncio.create_task(renew(database, job_id, claimed["run_id"], stop, lost))
    context = attached_context(claimed["trace"])
    try:
        with tracer().start_as_current_span("import.process", context=context):
            await pipeline(database, storage, job_id, claimed, lost)
    except LostLease:
        logger.info("lease lost job=%s run=%s", job_id, claimed["run_id"])
    except FatalJobError as exc:
        logger.info("import failed job=%s code=%s phase=%s", job_id, exc.code, exc.phase)
        await finish_failure(
            database,
            job_id,
            claimed["run_id"],
            code=exc.code,
            message=exc.message,
            phase=exc.phase,
            retryable=False,
        )
    except RetryableError as exc:
        logger.info("import retry job=%s code=%s phase=%s", job_id, exc.code, exc.phase)
        await finish_failure(
            database,
            job_id,
            claimed["run_id"],
            code=exc.code,
            message=exc.message,
            phase=exc.phase,
            retryable=True,
        )
    finally:
        stop.set()
        renewal.cancel()
        try:
            await renewal
        except asyncio.CancelledError:
            pass


async def _run(job_id: str, generation: int):
    database = Database(database_url())
    try:
        await handle(database, Storage(storage_root()), job_id, generation)
    finally:
        await database.close()


@celery_app.task(name="price_control.process_import")
def process_import(job_id: str, generation: int) -> None:
    try:
        asyncio.run(_run(str(job_id), int(generation)))
    except Reject:
        raise
    except Exception:
        logger.exception("worker delivery failed job=%s", job_id)
        raise Reject("retry delivery", requeue=True) from None


@worker_process_init.connect
def _process_init(**_kwargs):
    os.umask(0o027)
    setup_telemetry("price-control-worker")
    READY.write_text("ok", encoding="ascii")


@worker_ready.connect
def _worker_ready(**_kwargs):
    READY.write_text("ok", encoding="ascii")


if __name__ == "__main__":
    celery_app.worker_main()
