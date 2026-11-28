import asyncio
from contextlib import asynccontextmanager, suppress
from typing import Annotated
from uuid import UUID, uuid4

from club.db import Database
from club.security import internal, organizer
from club.web import ApiError, Page, create_app
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Response
from pydantic import AwareDatetime
from sqlalchemy import select

from analytics_service.config import settings
from analytics_service.historical import historical_detail, historical_list, validate_cutoff
from analytics_service.models import EventProjection, ExportJob
from analytics_service.projections import consume, rebuild
from analytics_service.reports import dashboard, event_detail, list_reports, report_date
from analytics_service.schemas import Dashboard, EventDetail, EventReport, Export
from analytics_service.worker import dispatch_exports, generate

database = Database(settings.database_url)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [
        asyncio.create_task(coro)
        for coro in (consume(settings, database), dispatch_exports(database))
    ]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks)


app = create_app(settings, database, lifespan)
router = APIRouter(prefix="/api/v1/analytics", tags=["Отчёты"], dependencies=[Depends(organizer)])
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/dashboard")
async def overview() -> Dashboard:
    return await dashboard(database)


@router.get("/events")
async def events(
    as_of: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    history_at: AwareDatetime | None = None,
) -> Page[EventReport]:
    validate_cutoff(as_of, history_at)
    if history_at is not None:
        reports = await historical_list(settings, app.state.http, history_at)
        return Page(
            items=reports[offset : offset + limit], total=len(reports), limit=limit, offset=offset
        )
    items, total = await list_reports(
        database, report_date(as_of, settings.club_timezone), limit=limit, offset=offset
    )
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/events/{event_id}")
async def report(
    event_id: UUID, as_of: str | None = None, history_at: AwareDatetime | None = None
) -> EventDetail:
    validate_cutoff(as_of, history_at)
    if history_at is not None:
        return await historical_detail(settings, app.state.http, history_at, event_id)
    return await event_detail(
        database, settings, app.state.http, event_id, report_date(as_of, settings.club_timezone)
    )


@router.get("/attendance")
async def attendance(
    as_of: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    history_at: AwareDatetime | None = None,
) -> Page[EventReport]:
    validate_cutoff(as_of, history_at)
    if history_at is not None:
        reports = await historical_list(settings, app.state.http, history_at, past_only=True)
        return Page(
            items=reports[offset : offset + limit], total=len(reports), limit=limit, offset=offset
        )
    items, total = await list_reports(
        database,
        report_date(as_of, settings.club_timezone),
        limit=limit,
        offset=offset,
        past_only=True,
    )
    return Page(items=items, total=total, limit=limit, offset=offset)


def xlsx(content: bytes) -> Response:
    return Response(
        content,
        media_type=XLSX,
        headers={
            "Content-Disposition": 'attachment; filename="studentclub-report.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/export",
    responses={
        200: {"content": {XLSX: {"schema": {"type": "string", "format": "binary"}}}},
        202: {"model": Export},
    },
    response_class=Response,
)
async def download(
    event_id: UUID | None = None,
    as_of: str | None = None,
    prefer: Annotated[str | None, Header()] = None,
    history_at: AwareDatetime | None = None,
) -> Response:
    validate_cutoff(as_of, history_at)
    cutoff = history_at or report_date(as_of, settings.club_timezone)
    if prefer and "respond-async" in (item.strip().lower() for item in prefer.split(",")):
        if history_at is not None and event_id is not None:
            await historical_detail(settings, app.state.http, history_at, event_id)
        async with database.sessions.begin() as session:
            if (
                history_at is None
                and event_id
                and await session.get(EventProjection, event_id) is None
            ):
                raise ApiError(404, "EVENT_NOT_FOUND", "Мероприятие отсутствует в отчётах")
            job = ExportJob(id=uuid4(), event_id=event_id, as_of=cutoff, history_at=history_at)
            session.add(job)
            await session.flush()
        return Response(
            Export.model_validate(job).model_dump_json(),
            media_type="application/json",
            status_code=202,
            headers={
                "Location": f"/api/v1/analytics/exports/{job.id}",
                "Preference-Applied": "respond-async",
            },
        )
    return xlsx(await generate(database, cutoff, event_id, history_at=history_at))


@router.get("/exports/{job_id}")
async def export_status(job_id: UUID) -> Export:
    async with database.sessions() as session:
        job = await session.get(ExportJob, job_id)
        if job is None:
            raise ApiError(404, "EXPORT_NOT_FOUND", "Отчёт не найден")
        return Export.model_validate(job)


@router.get(
    "/exports/{job_id}/download",
    response_class=Response,
    responses={
        200: {"content": {XLSX: {"schema": {"type": "string", "format": "binary"}}}},
    },
)
async def download_ready(job_id: UUID) -> Response:
    async with database.sessions() as session:
        row = (
            await session.execute(
                select(ExportJob.status, ExportJob.file).where(ExportJob.id == job_id)
            )
        ).first()
        if row is None:
            raise ApiError(404, "EXPORT_NOT_FOUND", "Отчёт не найден")
        if row.status != "completed":
            raise ApiError(
                409, "EXPORT_UNAVAILABLE", "Отчёт ещё формируется или завершился с ошибкой"
            )
        return xlsx(row.file)


@app.post("/internal/analytics/rebuild", include_in_schema=False, dependencies=[Depends(internal)])
async def restore() -> dict[str, int]:
    return await rebuild(settings, database, app.state.http)


app.include_router(router)
