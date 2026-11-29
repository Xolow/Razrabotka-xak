import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC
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
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime
from sqlalchemy import URL, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from . import service
from .demo import router as demo_router
from .export import workbook
from .inputs import MAX_BYTES, InputError
from .schemas import (
    BatchResult,
    CheckDetail,
    CheckResult,
    CheckStatus,
    ImportIssueResult,
    Page,
    Risk,
    StatusUpdate,
    Summary,
)
from .storage import Batch, Check, Database, ImportIssue

SOURCE_TYPES = Literal["labels", "cash_prices", "complaints"]
WEB_ROOT = Path(__file__).with_name("web")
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
    if batch is None:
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
    statement = select(Batch)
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
    items = await session.scalars(
        statement.order_by(*service.ordered_checks()).offset(offset).limit(limit)
    )
    return {
        "items": list(items),
        "total": await service.count(session, statement),
        "offset": offset,
        "limit": limit,
    }


@batches.get("/{batch_id}/summary", response_model=Summary)
async def read_summary(batch: BatchDependency, session: Session):
    return await service.summary(session, batch)


@batches.get("/{batch_id}/export.xlsx")
async def export(batch: BatchDependency, session: Session) -> Response:
    check_rows = list(
        await session.scalars(
            select(Check).where(Check.batch_id == batch.id).order_by(*service.ordered_checks())
        )
    )
    issue_rows = await session.scalars(
        select(ImportIssue)
        .where(ImportIssue.batch_id == batch.id)
        .order_by(ImportIssue.source, ImportIssue.row_number, ImportIssue.id)
    )
    report = service.summarize(batch, check_rows)
    content = await run_in_threadpool(
        workbook,
        [CheckResult.model_validate(row) for row in check_rows],
        report,
        [ImportIssueResult.model_validate(row) for row in issue_rows],
    )
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="price-control.xlsx"'},
    )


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


router.include_router(batches)
router.include_router(checks)


def create_app(database_url: str | None = None, timezone: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_zone = timezone or os.getenv("PRICING_TIMEZONE", "Europe/Moscow")
        ZoneInfo(resolved_zone)
        database = Database(
            database_url
            or os.getenv("PRICING_DATABASE_URL")
            or URL.create(
                "postgresql+asyncpg",
                username="price",
                password=os.getenv("PRICING_DB_PASSWORD", "price_control_local"),
                host=os.getenv("PRICING_DB_HOST", "127.0.0.1"),
                port=5432,
                database="price_control",
            )
        )
        app.state.database = database
        app.state.timezone = resolved_zone
        try:
            await database.create_schema()
            yield
        finally:
            await database.close()

    app = FastAPI(
        title="Контроль расхождений цен",
        description="Загрузка ценников, кассовых цен и обращений. Оценка риска и задания на проверку.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.include_router(router)
    app.include_router(demo_router)
    app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")

    @app.get("/", include_in_schema=False)
    async def root():
        return FileResponse(WEB_ROOT / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/health/live", tags=["Сервис"])
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Сервис"])
    async def ready(session: Session):
        await session.execute(text("SELECT 1"))
        return {"status": "ready"}

    return app


app = create_app()
