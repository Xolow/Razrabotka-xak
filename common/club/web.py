import asyncio
import logging
import re
from contextlib import asynccontextmanager, suppress
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from club import metrics
from club.config import Settings
from club.db import Database
from club.outbox import Outbox, run_outbox

logger = logging.getLogger(__name__)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


@asynccontextmanager
async def empty_lifespan(_: FastAPI):
    yield


def create_app(
    settings: Settings, database: Database, lifespan=None, *, outbox: bool = False
) -> FastAPI:
    @asynccontextmanager
    async def managed_lifespan(application: FastAPI):
        dispatch = None
        try:
            async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
                application.state.http = client
                async with (lifespan or empty_lifespan)(application):
                    if outbox:
                        dispatch = asyncio.create_task(run_outbox(settings, database))
                    try:
                        yield
                    finally:
                        if dispatch:
                            dispatch.cancel()
                            with suppress(asyncio.CancelledError):
                                await dispatch
        finally:
            await database.engine.dispose()

    app = FastAPI(
        title=f"StudentClub · {settings.service.capitalize()} Service",
        version="1.0.0",
        docs_url=f"/docs/{settings.service}",
        openapi_url=f"/openapi/{settings.service}.json",
        swagger_ui_oauth2_redirect_url=None,
        redoc_url=None,
        lifespan=managed_lifespan,
        responses={status: {"model": ErrorResponse} for status in (401, 404, 409, 422, 503)},
    )
    app.state.settings = settings
    app.state.database = database

    def build_error(request: Request, error: ApiError) -> JSONResponse:
        request.state.error_code = error.code
        return JSONResponse(
            {
                "error": {
                    "code": error.code,
                    "message": error.message,
                    "details": error.details,
                    "request_id": request.state.request_id,
                }
            },
            status_code=error.status,
        )

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError):
        return build_error(request, error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        details = [{"location": item["loc"], "type": item["type"]} for item in error.errors()]
        return build_error(
            request, ApiError(422, "VALIDATION_ERROR", "Проверьте поля запроса", details)
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        messages = {404: "Маршрут не найден", 405: "Метод запроса недоступен"}
        response = build_error(
            request,
            ApiError(
                error.status_code,
                f"HTTP_{error.status_code}",
                messages.get(error.status_code, "Ошибка запроса"),
            ),
        )
        response.headers.update(error.headers or {})
        return response

    @app.exception_handler(SQLAlchemyError)
    async def db_error(request: Request, error: SQLAlchemyError):
        logger.error("%s database error: %s", settings.service, type(error).__name__)
        return build_error(request, ApiError(503, "SERVICE_UNAVAILABLE", "База данных недоступна"))

    @app.middleware("http")
    async def observe(request: Request, call_next):
        supplied = request.headers.get("X-Request-ID", "")
        request.state.request_id = (
            supplied if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied) else uuid4().hex
        )
        started = monotonic()
        try:
            response = await call_next(request)
        except Exception as error:  # noqa: BLE001 — API boundary redacts exception details.
            logger.error("%s unexpected error: %s", settings.service, type(error).__name__)
            response = build_error(request, ApiError(500, "INTERNAL_ERROR", "Внутренняя ошибка"))
        response.headers["X-Request-ID"] = request.state.request_id
        route = getattr(request.scope.get("route"), "path", "unmatched")
        labels = (settings.service, request.method, route)
        metrics.requests.labels(*labels, response.status_code).inc()
        metrics.duration.labels(*labels).observe(monotonic() - started)
        error_code = getattr(request.state, "error_code", "rejected")
        if request.method == "POST" and route in {
            "/api/v1/registrations",
            "/internal/registrations/import",
        }:
            metrics.registration_requests.labels(
                settings.service,
                "accepted" if response.status_code < 300 else error_code,
            ).inc()
        if error_code == "DUPLICATE_REGISTRATION":
            metrics.duplicates.labels(settings.service).inc()
        return response

    @app.get("/health/live", include_in_schema=False)
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready():
        async with (
            asyncio.timeout(settings.request_timeout),
            database.engine.connect() as connection,
        ):
            await connection.execute(text("SELECT 1"))
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    async def scrape():
        values = {"studentclub_service_up": 1}
        async with database.sessions() as session:
            try:
                if outbox:
                    values["studentclub_outbox_pending"] = await session.scalar(
                        select(func.count())
                        .select_from(Outbox)
                        .where(Outbox.published_at.is_(None))
                    )
                if settings.service == "import":
                    row = (
                        await session.execute(
                            text("SELECT count(*), coalesce(sum(error_count), 0) FROM import_jobs")
                        )
                    ).one()
                    values["studentclub_import_jobs"] = row[0]
                    values["studentclub_import_errors"] = row[1]
            except SQLAlchemyError:
                values["studentclub_service_up"] = 0
        content, content_type = metrics.render(settings.service, values)
        return Response(content, headers={"Content-Type": content_type})

    return app
