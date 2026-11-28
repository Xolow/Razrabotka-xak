from hmac import compare_digest
from typing import Annotated

import httpx
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from club.web import ApiError

bearer = HTTPBearer(auto_error=False)
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def unauthorized() -> ApiError:
    return ApiError(401, "UNAUTHORIZED", "Войдите в систему")


async def internal(request: Request) -> None:
    token = request.app.state.settings.internal_token
    supplied = request.headers.get("X-Internal-Token", "")
    if not token or not compare_digest(supplied.encode(), token.encode()):
        raise unauthorized()


async def organizer(request: Request, credentials: Bearer) -> str:
    if credentials is None:
        raise unauthorized()
    settings = request.app.state.settings
    try:
        response = await request.app.state.http.get(
            f"{settings.auth_url}/internal/auth/session",
            headers={
                "Authorization": f"Bearer {credentials.credentials}",
                "X-Internal-Token": settings.internal_token,
            },
        )
        if response.status_code in (401, 403):
            raise unauthorized()
        response.raise_for_status()
        return response.json()["username"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Сервис авторизации недоступен") from error
