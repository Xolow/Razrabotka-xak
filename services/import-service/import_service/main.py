import asyncio
from collections import Counter
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from io import BytesIO
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from club.db import Database
from club.security import organizer
from club.web import ApiError, Page, create_app
from fastapi import Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from sqlalchemy import func, select

from .config import settings
from .jobs import dispatch_jobs
from .models import ImportError, ImportJob
from .processing import Preview, SourceAPI, UpstreamUnavailable
from .schemas import Job, PreviewRow, PreviewSummary, RowError
from .storage import read_upload, save_source
from .workbook import FileType, InvalidWorkbook, read_workbook

database = Database(settings.database_url)
zone = ZoneInfo(settings.club_timezone)
SAMPLE_SIZE = 50
PREFIX = "/api/v1/imports"
Actor = Annotated[str, Depends(organizer)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


@asynccontextmanager
async def lifespan(_):
    dispatch = asyncio.create_task(dispatch_jobs(database))
    try:
        yield
    finally:
        dispatch.cancel()
        with suppress(asyncio.CancelledError):
            await dispatch


app = create_app(settings, database, lifespan=lifespan, outbox=True)


async def parse(file: UploadFile, kind: FileType):
    name, content = await read_upload(file)
    try:
        rows = await asyncio.to_thread(read_workbook, BytesIO(content), kind, zone)
    except InvalidWorkbook as exc:
        raise ApiError(422, "INVALID_IMPORT_FILE", str(exc)) from exc
    if not rows:
        raise ApiError(422, "INVALID_IMPORT_FILE", "В файле отсутствуют строки данных")
    return name, content, rows


@app.post(PREFIX + "/preview", response_model=PreviewSummary)
async def preview_import(
    actor: Actor,
    file: Annotated[UploadFile, File()],
    file_type: Annotated[FileType, Form()],
):
    _, _, rows = await parse(file, file_type)
    counters = Counter()
    samples = []
    errors = []
    async with httpx.AsyncClient(
        timeout=settings.request_timeout, headers={"X-Internal-Token": settings.internal_token}
    ) as http:
        checker = Preview(SourceAPI(http, settings.student_url, settings.event_url), file_type)
        try:
            for index, row in enumerate(rows):
                result = await checker.evaluate(row)
                counters[result.status] += 1
                if index < SAMPLE_SIZE:
                    samples.append(
                        PreviewRow(
                            row_number=row.number,
                            external_id=row.external_id,
                            status=result.status,
                            values=row.values,
                        )
                    )
                if result.issue is not None and len(errors) < SAMPLE_SIZE:
                    errors.append(RowError.model_validate(result.issue))
        except UpstreamUnavailable as exc:
            raise ApiError(503, "SERVICE_UNAVAILABLE", str(exc)) from exc
    return PreviewSummary(
        file_type=file_type,
        total_rows=len(rows),
        valid_rows=counters["valid"],
        duplicate_rows=counters["duplicate"],
        error_count=counters["error"],
        errors=errors,
        rows=samples,
    )


@app.post(PREFIX, response_model=Job, status_code=202)
async def start_import(
    actor: Actor,
    file: Annotated[UploadFile, File()],
    file_type: Annotated[FileType, Form()],
):
    name, content, rows = await parse(file, file_type)
    job = ImportJob(id=uuid4(), file_type=file_type, filename=name, total_rows=len(rows))
    try:
        await asyncio.to_thread(save_source, settings.import_dir, job.id, content)
    except OSError as exc:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Хранилище файлов импорта недоступно") from exc
    async with database.sessions.begin() as session:
        session.add(job)
        await session.flush()
        return Job.model_validate(job)


@app.get(PREFIX, response_model=Page[Job])
async def list_imports(actor: Actor, limit: Limit = 50, offset: Offset = 0):
    async with database.sessions.begin() as session:
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        total = await session.scalar(select(func.count()).select_from(ImportJob))
        jobs = await session.scalars(
            select(ImportJob)
            .order_by(ImportJob.created_at.desc(), ImportJob.id)
            .limit(limit)
            .offset(offset)
        )
        return Page[Job](
            items=[Job.model_validate(item) for item in jobs],
            total=total,
            limit=limit,
            offset=offset,
        )


async def get_job(session, job_id: UUID, *, lock: bool = False) -> ImportJob:
    job = await session.get(ImportJob, job_id, with_for_update=lock)
    if job is None:
        raise ApiError(404, "IMPORT_NOT_FOUND", "Задача импорта не найдена")
    return job


@app.get(PREFIX + "/{job_id}", response_model=Job)
async def import_detail(job_id: UUID, actor: Actor):
    async with database.sessions() as session:
        return await get_job(session, job_id)


@app.post(PREFIX + "/{job_id}/retry", response_model=Job, status_code=202)
async def retry_import(job_id: UUID, actor: Actor):
    async with database.sessions.begin() as session:
        job = await get_job(session, job_id, lock=True)
        if job.status != "failed":
            raise ApiError(409, "IMPORT_NOT_FAILED", "Повторить можно только прерванный импорт")
        job.status = "pending"
        job.dispatch_after = datetime.now(UTC)
        job.publish_errors = 0
        job.finished_at = None
        job.failure_reason = None
        return Job.model_validate(job)


@app.get(PREFIX + "/{job_id}/errors", response_model=Page[RowError])
async def list_errors(job_id: UUID, actor: Actor, limit: Limit = 50, offset: Offset = 0):
    async with database.sessions.begin() as session:
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        job = await get_job(session, job_id)
        errors = await session.scalars(
            select(ImportError)
            .where(ImportError.job_id == job_id)
            .order_by(ImportError.row_number)
            .limit(limit)
            .offset(offset)
        )
        return Page[RowError](
            items=[RowError.model_validate(item) for item in errors],
            total=job.error_count,
            limit=limit,
            offset=offset,
        )


def errors_xlsx(errors: list[ImportError]) -> bytes:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Ошибки импорта")
    sheet.freeze_panes = "A2"
    sheet.append(["Строка Excel", "Код ошибки", "Описание", "ID записи", "ID конфликтующей записи"])

    for item in errors:
        text_cells = []
        for value in (item.code, item.message, item.external_id, item.conflicting_external_id):
            cell = WriteOnlyCell(sheet, value=value)
            if value is not None:
                cell.data_type = "s"
            text_cells.append(cell)
        sheet.append([item.row_number, *text_cells])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@app.get(
    PREFIX + "/{job_id}/export-errors",
    response_class=Response,
    responses={
        200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}}
    },
)
async def export_errors(job_id: UUID, actor: Actor):
    async with database.sessions() as session:
        await get_job(session, job_id)
        errors = (
            await session.scalars(
                select(ImportError)
                .where(ImportError.job_id == job_id)
                .order_by(ImportError.row_number)
            )
        ).all()
    content = await asyncio.to_thread(errors_xlsx, errors)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="import-errors-{job_id}.xlsx"'},
    )
