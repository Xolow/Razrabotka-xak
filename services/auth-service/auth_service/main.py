from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from club.db import Database
from club.security import Bearer, internal, unauthorized
from club.web import ErrorResponse, Page, create_app
from fastapi import APIRouter, Depends, FastAPI, Query, Response

from auth_service.schemas import (
    AccessToken,
    Login,
    Organizer,
    OrganizerCreate,
    OrganizerIdentity,
    PasswordChange,
    PasswordReset,
)
from auth_service.service import AuthService, AuthSettings

settings = AuthSettings(service="auth")
database = Database(settings.database_url)
service = AuthService(database, settings)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await service.initialize()
    yield


app = create_app(settings, database, lifespan)
router = APIRouter(prefix="/api/v1/auth", tags=["Организаторы"])


def access_token(credentials: Bearer) -> str:
    if credentials is None or len(credentials.credentials) != 43:
        raise unauthorized()
    return credentials.credentials


@router.post("/login")
async def login(data: Login, response: Response) -> AccessToken:
    response.headers["Cache-Control"] = "no-store"
    return await service.login(data)


@router.get("/me")
async def me(token: str = Depends(access_token)) -> Organizer:
    return await service.identify(token)


@router.post("/logout", status_code=204)
async def logout(token: str = Depends(access_token)) -> Response:
    await service.logout(token)
    return Response(status_code=204)


@router.get("/organizers", responses={403: {"model": ErrorResponse}})
async def list_organizers(
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
    token: str = Depends(access_token),
) -> Page[Organizer]:
    response.headers["Cache-Control"] = "no-store"
    return await service.list_organizers(token, limit, offset)


@router.post("/organizers", status_code=201, responses={403: {"model": ErrorResponse}})
async def create_organizer(data: OrganizerCreate, token: str = Depends(access_token)) -> Organizer:
    return await service.create_organizer(token, data)


@router.patch("/password", status_code=204, responses={400: {"model": ErrorResponse}})
async def change_password(data: PasswordChange, token: str = Depends(access_token)) -> Response:
    await service.change_password(token, data)
    return Response(status_code=204)


@router.post(
    "/organizers/{organizer_id}/reset-password",
    status_code=204,
    responses={400: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
async def reset_password(
    organizer_id: UUID, data: PasswordReset, token: str = Depends(access_token)
) -> Response:
    await service.reset_password(token, organizer_id, data.new_password)
    return Response(status_code=204)


@app.get("/internal/auth/session", include_in_schema=False, dependencies=[Depends(internal)])
async def identify(token: str = Depends(access_token)) -> OrganizerIdentity:
    return await service.identify(token)


app.include_router(router)
