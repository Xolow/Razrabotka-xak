from contextlib import asynccontextmanager

from club.db import Database
from club.security import Bearer, internal, unauthorized
from club.web import create_app
from fastapi import APIRouter, Depends, FastAPI, Response

from auth_service.schemas import AccessToken, Login, Organizer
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


@app.get("/internal/auth/session", include_in_schema=False, dependencies=[Depends(internal)])
async def identify(token: str = Depends(access_token)) -> Organizer:
    return await service.identify(token)


app.include_router(router)
