from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime
from sqlalchemy import String, cast, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from . import service
from .demo import router as demo_router
from .export import stream_checks, workbook
from .files import Storage, storage_writable
from .inputs import MAX_BYTES, InputError
from .jobs import JobRejected, accept_import, job_result, list_jobs, read_job
from .observability import current_context, instrument_app, instrument_engine, setup_telemetry
from .replay import ReplayQueryError, parse_replay_moment
from .schemas import (
    BatchResult,
    CheckDetail,
    CheckResult,
    CheckStatus,
    CompareResult,
    Heatmap,
    ImportIssueResult,
    ImportJobResult,
    IncidentDetail,
    IncidentPage,
    IncidentTimeline,
    Page,
    PriorityCheck,
    QualityDetail,
    QualityMap,
    ReplayResult,
    Risk,
    ShiftPlan,
    StatusUpdate,
    Summary,
)
from .settings import database_url as configured_database_url
from .settings import storage_root, timezone_name
from .storage import Batch, Check, Database, ImportIssue

SOURCE_TYPES = Literal["labels", "cash_prices", "complaints"]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]


async def session_for(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.database.sessions() as session:
        yield session


Session = Annotated[AsyncSession, Depends(session_for)]
router = APIRouter(prefix="/api/v1")
checks = APIRouter(prefix="/checks", tags=["Проверки"])
batches = APIRouter(prefix="/batches", tags=["Загрузки"])


async def get_batch(batch_id: UUID, session: Session) -> Batch:
    batch = await session.get(Batch, batch_id)
    if batch is None or not batch.published:
        raise HTTPException(404, "Загрузка не найдена")
    return batch


BatchDependency = Annotated[Batch, Depends(get_batch)]


@batches.post("", response_model=BatchResult, status_code=201)
async def upload(
    request: Request,
    response: Response,
    session: Session,
    labels: Annotated[UploadFile, File(description="Таблица ценников")],
    cash_prices: Annotated[UploadFile, File(description="Таблица кассовых цен")],
    complaints: Annotated[UploadFile, File(description="Таблица обращений")],
    as_of: Annotated[AwareDatetime | None, Form()] = None,
    print_delay_minutes: Annotated[int, Form(ge=0, le=10080)] = 120,
) -> Batch:
    files = {"labels": labels, "cash_prices": cash_prices, "complaints": complaints}
    sources = {}
    try:
        for kind, upload_file in files.items():
            data = await upload_file.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise HTTPException(413, f"Файл {kind} превышает допустимый объём")
            sources[kind] = (Path(upload_file.filename or kind).name, data)
    finally:
        for upload_file in files.values():
            await upload_file.close()

    try:
        cutoff = as_of.astimezone(UTC) if as_of is not None else None
    except OverflowError as error:
        raise HTTPException(422, "Дата среза вне допустимого диапазона UTC") from error
    timezone = request.app.state.timezone
    key = service.fingerprint(sources, timezone, cutoff, print_delay_minutes)
    replay = await service.existing_batch(session, key)
    if replay is not None:
        response.status_code = 200
        response.headers["Location"] = f"/api/v1/batches/{replay.id}"
        return replay
    await session.rollback()
    try:
        dataset, result = await run_in_threadpool(
            service.calculate, sources, timezone, cutoff, print_delay_minutes
        )
    except (InputError, ValueError, OverflowError) as error:
        raise HTTPException(422, str(error)) from error

    batch, created = await service.save_batch(
        session,
        key=key,
        dataset=dataset,
        result=result,
        timezone=timezone,
        print_delay_minutes=print_delay_minutes,
    )
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/batches/{batch.id}"
    return batch


@batches.get("", response_model=Page[BatchResult])
async def list_batches(session: Session, offset: Offset = 0, limit: Limit = 50):
    statement = select(Batch).where(Batch.published.is_(True))
    items = await session.scalars(
        statement.order_by(Batch.uploaded_at.desc(), Batch.id).offset(offset).limit(limit)
    )
    return {
        "items": list(items),
        "total": await service.count(session, statement),
        "offset": offset,
        "limit": limit,
    }


@batches.get("/{batch_id}", response_model=BatchResult)
async def batch_info(batch: BatchDependency) -> Batch:
    return batch


@batches.get("/{batch_id}/issues", response_model=Page[ImportIssueResult])
async def issue_list(
    batch: BatchDependency,
    session: Session,
    source: SOURCE_TYPES | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    statement = select(ImportIssue).where(ImportIssue.batch_id == batch.id)
    if source:
        statement = statement.where(ImportIssue.source == source)
    items = await session.scalars(
        statement.order_by(ImportIssue.source, ImportIssue.row_number, ImportIssue.id)
        .offset(offset)
        .limit(limit)
    )
    return {
        "items": list(items),
        "total": await service.count(session, statement),
        "offset": offset,
        "limit": limit,
    }


@batches.get("/{batch_id}/checks", response_model=Page[CheckResult])
async def check_list(
    batch: BatchDependency,
    session: Session,
    store_id: Annotated[str | None, Query(max_length=255)] = None,
    product_id: Annotated[str | None, Query(max_length=255)] = None,
    risk: Risk | None = None,
    status: CheckStatus | None = None,
    current: bool | None = None,
    day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    statement = select(Check).where(Check.batch_id == batch.id)
    for column, value in (
        (Check.store_id, store_id),
        (Check.product_id, product_id),
        (Check.risk, risk),
        (Check.status, status),
    ):
        if value is not None:
            statement = statement.where(column == value)
    if current is not None:
        statement = statement.where(
            Check.ended_at.is_(None) if current else Check.ended_at.is_not(None)
        )
    if day is not None:
        zone = ZoneInfo(batch.timezone)
        start = datetime.combine(datetime.strptime(day, "%Y-%m-%d").date(), time.min, tzinfo=zone)
        statement = statement.where(
            Check.started_at < start + timedelta(days=1),
            or_(Check.ended_at.is_(None), Check.ended_at > start),
            cast(Check.reason_codes, String).contains("price_difference"),
        )
    items = await session.scalars(
        statement.order_by(*service.ordered_checks()).offset(offset).limit(limit)
    )
    return {
        "items": list(items),
        "total": await service.count(session, statement),
        "offset": offset,
        "limit": limit,
    }


@batches.get("/{batch_id}/priority", response_model=list[PriorityCheck])
async def priority(
    batch: BatchDependency,
    session: Session,
    store_id: Annotated[str, Query(min_length=1, max_length=255)],
):
    return await service.priority_queue(session, batch, store_id)


@batches.get("/{batch_id}/heatmap", response_model=Heatmap)
async def heatmap(batch: BatchDependency, session: Session):
    return await service.risk_heatmap(session, batch)


@batches.get("/{batch_id}/quality", response_model=QualityMap)
async def quality_map(batch: BatchDependency, session: Session):
    try:
        return await service.quality_map(session, batch)
    except service.DerivedMissing as error:
        raise HTTPException(409, str(error)) from error


@batches.get("/{batch_id}/quality/pairs", response_model=QualityDetail)
async def quality_pairs(
    batch: BatchDependency,
    session: Session,
    store_id: Annotated[str, Query(min_length=1, max_length=255)],
    day: Annotated[str, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")],
    reason: Annotated[str | None, Query(max_length=32)] = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    try:
        moment = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError as error:
        raise HTTPException(422, "Укажите день в формате ГГГГ-ММ-ДД") from error
    try:
        return await service.quality_detail(
            session,
            batch,
            store_id=store_id,
            day=moment,
            reason=reason,
            offset=offset,
            limit=limit,
        )
    except service.DerivedMissing as error:
        raise HTTPException(409, str(error)) from error


@batches.get("/{batch_id}/shift-plan", response_model=ShiftPlan)
async def shift(
    batch: BatchDependency,
    session: Session,
    store_id: Annotated[str, Query(min_length=1, max_length=255)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Offset = 0,
):
    return await service.shift_queue(session, batch, store_id, limit, offset)


@batches.get("/{batch_id}/incidents", response_model=IncidentPage)
async def incidents(
    batch: BatchDependency,
    session: Session,
    store_id: Annotated[str | None, Query(max_length=255)] = None,
    date_from: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    date_to: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    start, end = _period(batch, date_from, date_to)
    return await service.incident_page(
        session,
        batch,
        store_id=store_id or None,
        period_start=start,
        period_end=end,
        offset=offset,
        limit=limit,
    )


@batches.get("/{batch_id}/incidents/{token}", response_model=IncidentDetail)
async def incident(
    batch: BatchDependency,
    token: str,
    session: Session,
    date_from: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    date_to: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    start, end = _period(batch, date_from, date_to)
    try:
        return await service.incident_detail(
            session,
            batch,
            token,
            period_start=start,
            period_end=end,
            offset=offset,
            limit=limit,
        )
    except service.DerivedMissing as error:
        raise HTTPException(404, str(error)) from error


@batches.get("/{batch_id}/incidents/{token}/timeline", response_model=IncidentTimeline)
async def incident_timeline(
    batch: BatchDependency,
    token: str,
    session: Session,
    date_from: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    date_to: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    start, end = _period(batch, date_from, date_to)
    try:
        return await service.incident_timeline(
            session,
            batch,
            token,
            period_start=start,
            period_end=end,
            offset=offset,
            limit=limit,
        )
    except service.DerivedMissing as error:
        raise HTTPException(404, str(error)) from error


def _period(batch: Batch, date_from: str | None, date_to: str | None):
    zone = ZoneInfo(batch.timezone)
    start = None
    end = None
    if date_from:
        start = datetime.combine(datetime.strptime(date_from, "%Y-%m-%d").date(), time.min, tzinfo=zone)
        start = start.astimezone(UTC)
    if date_to:
        end = datetime.combine(datetime.strptime(date_to, "%Y-%m-%d").date(), time.min, tzinfo=zone)
        end = (end + timedelta(days=1)).astimezone(UTC)
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "Дата начала периода должна быть не позже даты окончания")
    return start, end


@router.get("/compare", response_model=CompareResult)
async def compare(
    session: Session,
    previous_id: Annotated[UUID, Query(alias="previous")],
    current_id: Annotated[UUID, Query(alias="current")],
    offset: Offset = 0,
    limit: Limit = 100,
):
    previous = await session.get(Batch, previous_id)
    current = await session.get(Batch, current_id)
    if previous is None or not previous.published or current is None or not current.published:
        raise HTTPException(404, "Загрузка не найдена")
    try:
        return await service.compare_batches(session, previous, current, offset=offset, limit=limit)
    except service.DerivedMissing as error:
        raise HTTPException(409, str(error)) from error


@batches.get("/{batch_id}/summary", response_model=Summary)
async def read_summary(batch: BatchDependency, session: Session):
    return await service.summary(session, batch)


@batches.get("/{batch_id}/export.xlsx")
async def export(batch: BatchDependency, session: Session) -> Response:
    compact = batch.counts.get("import_mode") == "manifest" or int(batch.counts.get("checks") or 0) > 20_000
    issue_rows = []
    if not compact:
        issue_rows = list(
            await session.scalars(
                select(ImportIssue)
                .where(ImportIssue.batch_id == batch.id)
                .order_by(ImportIssue.source, ImportIssue.row_number, ImportIssue.id)
            )
        )
        check_rows = list(
            await session.scalars(
                select(Check).where(Check.batch_id == batch.id).order_by(*service.ordered_checks())
            )
        )
        report = service.summarize(batch, check_rows)
        checks = [CheckResult.model_validate(row) for row in check_rows]
    else:
        report = await service.summary(session, batch)
        checks = []
    content = await run_in_threadpool(
        workbook,
        checks,
        report,
        [ImportIssueResult.model_validate(row) for row in issue_rows],
        batch.timezone,
        compact,
    )
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="price-control.xlsx"'},
    )


@batches.get("/{batch_id}/export.csv")
async def export_csv(
    request: Request,
    batch: BatchDependency,
    store_id: Annotated[str | None, Query(max_length=255)] = None,
    product_id: Annotated[str | None, Query(max_length=255)] = None,
    risk: Risk | None = None,
    status: CheckStatus | None = None,
    current: bool | None = None,
    day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
):
    database = request.app.state.database

    async def body():
        async with database.sessions() as session:
            async for chunk in stream_checks(
                session,
                batch,
                store_id=store_id,
                product_id=product_id,
                risk=risk,
                status=status,
                current=current,
                day=day,
            ):
                yield chunk

    return StreamingResponse(
        body(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="price-control.csv"'},
    )


@checks.get("/{check_id}/replay", response_model=ReplayResult)
async def replay_check(
    check_id: UUID,
    session: Session,
    as_of: Annotated[str | None, Query()] = None,
):
    item = await session.get(Check, check_id)
    if item is None:
        raise HTTPException(404, "Проверка не найдена")
    batch = await session.get(Batch, item.batch_id)
    if batch is None or not batch.published:
        raise HTTPException(404, "Загрузка не найдена")
    try:
        moment = parse_replay_moment(as_of, batch.as_of)
    except ReplayQueryError as error:
        raise HTTPException(422, str(error)) from error
    return await service.check_replay(session, item, batch, moment)


@checks.get("/{check_id}", response_model=CheckDetail)
async def detail(check_id: UUID, session: Session):
    item = await session.get(Check, check_id)
    if item is None:
        raise HTTPException(404, "Проверка не найдена")
    return await service.check_detail(session, item)


@checks.patch("/{check_id}/status", response_model=CheckDetail)
async def update_status(check_id: UUID, update: StatusUpdate, session: Session):
    item = await session.get(Check, check_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Проверка не найдена")
    try:
        await service.record_status(session, item, update.status, update.note)
    except service.InvalidTransition as error:
        raise HTTPException(409, str(error)) from error
    result = await service.check_detail(session, item)
    await session.commit()
    return result


def _cutoff(value: str | None) -> datetime | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise HTTPException(422, "Дата среза должна быть в формате ISO-8601") from error
    if parsed.utcoffset() is None:
        raise HTTPException(422, "Дата среза должна включать смещение часового пояса")
    try:
        return parsed.astimezone(UTC)
    except OverflowError as error:
        raise HTTPException(422, "Дата среза вне допустимого диапазона UTC") from error


@router.post("/import-jobs", response_model=ImportJobResult, status_code=202, tags=["Импорт"])
async def create_import_job(
    request: Request,
    response: Response,
    session: Session,
    labels: Annotated[UploadFile, File(description="Таблица ценников")],
    cash_prices: Annotated[UploadFile, File(description="Таблица кассовых цен")],
    complaints: Annotated[UploadFile, File(description="Таблица обращений")],
    as_of: Annotated[str | None, Form()] = None,
    print_delay_minutes: Annotated[int, Form(ge=0, le=10080)] = 120,
):
    """Принять три файла и поставить фоновое задание. Повтор отдаёт то же задание."""
    uploads = {"labels": labels, "cash_prices": cash_prices, "complaints": complaints}
    sources = {}
    try:
        for kind, upload_file in uploads.items():
            name = Path(upload_file.filename or kind).name
            if Path(name).suffix.lower() not in {".csv", ".xlsx"}:
                raise HTTPException(422, "Допустимы только файлы CSV и XLSX")
            data = await upload_file.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise HTTPException(413, f"Файл {kind} превышает допустимый объём")
            sources[kind] = (name, data)
    finally:
        for upload_file in uploads.values():
            await upload_file.close()
    try:
        job, status = await accept_import(
            session,
            request.app.state.storage,
            sources=sources,
            timezone=request.app.state.timezone,
            as_of=_cutoff(as_of),
            print_delay_minutes=print_delay_minutes,
            trace_context=current_context(),
        )
    except JobRejected as error:
        raise HTTPException(error.status_code, error.detail) from error
    response.status_code = status
    response.headers["Location"] = f"/api/v1/import-jobs/{job.id}"
    response.headers["Cache-Control"] = "no-store"
    return job_result(job)


@router.get("/import-jobs", response_model=Page[ImportJobResult], tags=["Импорт"])
async def import_job_list(
    response: Response, session: Session, offset: Offset = 0, limit: Limit = 50
):
    response.headers["Cache-Control"] = "no-store"
    return await list_jobs(session, offset, limit)


@router.get("/import-jobs/{job_id}", response_model=ImportJobResult, tags=["Импорт"])
async def import_job(job_id: UUID, response: Response, session: Session):
    response.headers["Cache-Control"] = "no-store"
    job = await read_job(session, job_id)
    if job is None:
        raise HTTPException(404, "Задание не найдено")
    return job_result(job)


router.include_router(batches)
router.include_router(checks)


def create_app(database_url: str | None = None, timezone: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_zone = timezone or timezone_name()
        ZoneInfo(resolved_zone)
        setup_telemetry("price-control-api")
        database = Database(database_url or configured_database_url())
        app.state.database = database
        app.state.timezone = resolved_zone
        app.state.storage = Storage(storage_root())
        instrument_engine(database.engine)
        try:
            yield
        finally:
            await database.close()

    app = FastAPI(
        title="Контроль расхождений цен",
        description="Загрузка ценников, кассовых цен и обращений. Оценка риска и задания на проверку.",
        version="1.1.0",
        lifespan=lifespan,
        redirect_slashes=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.include_router(router)
    app.include_router(demo_router)
    instrument_app(app)

    @app.get("/health/live", tags=["Сервис"])
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Сервис"])
    async def ready(session: Session):
        try:
            version = await session.scalar(text("SELECT version_num FROM alembic_version"))
        except Exception as error:
            raise HTTPException(503, "Сервис не готов") from error
        if not version or not storage_writable(storage_root()):
            raise HTTPException(503, "Сервис не готов")
        return {"status": "ready"}

    return app


app = create_app()
