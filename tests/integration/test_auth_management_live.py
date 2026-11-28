import asyncio
import secrets
from uuid import uuid4

import httpx
import pytest

pytestmark = pytest.mark.live

AUTH = "/api/v1/auth"


async def login(client: httpx.AsyncClient, username: str, password: str) -> httpx.Response:
    return await client.post(f"{AUTH}/login", json={"username": username, "password": password})


def bearer(response: httpx.Response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.raise_for_status().json()['access_token']}"}


def assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_manager_and_organizer_password_lifecycle(api: httpx.AsyncClient, base_url: str):
    username = f"live-auth-{uuid4().hex}"
    original, changed, reset = (secrets.token_urlsafe(24) for _ in range(3))
    manager = (await api.get(f"{AUTH}/me")).raise_for_status().json()
    assert manager["can_manage_organizers"] is True

    account_input = {"username": username, "password": original}
    created = await api.post(f"{AUTH}/organizers", json=account_input)
    assert created.status_code == 201
    organizer = created.json()
    assert organizer == {
        "id": organizer["id"],
        "username": username,
        "role": "organizer",
        "can_manage_organizers": False,
    }
    assert_error(
        await api.post(f"{AUTH}/organizers", json=account_input), 409, "ORGANIZER_USERNAME_TAKEN"
    )

    offset = 0
    while True:
        page = (
            (await api.get(f"{AUTH}/organizers", params={"limit": 100, "offset": offset}))
            .raise_for_status()
            .json()
        )
        assert page["limit"] == 100 and page["offset"] == offset
        if organizer in page["items"]:
            break
        assert offset + page["limit"] < page["total"]
        offset += page["limit"]

    password_url = f"{AUTH}/password"
    reset_url = f"{AUTH}/organizers/{organizer['id']}/reset-password"
    async with httpx.AsyncClient(base_url=base_url, timeout=15) as ordinary:
        first, second = [
            bearer(response)
            for response in await asyncio.gather(
                login(ordinary, username, original), login(ordinary, username, original)
            )
        ]
        assert first != second
        assert (
            await ordinary.get(f"{AUTH}/me", headers=first)
        ).raise_for_status().json() == organizer
        assert_error(
            await ordinary.get(f"{AUTH}/organizers", headers=first),
            403,
            "ORGANIZER_MANAGEMENT_FORBIDDEN",
        )
        assert_error(
            await ordinary.post(f"{AUTH}/organizers", headers=first, json=account_input),
            403,
            "ORGANIZER_MANAGEMENT_FORBIDDEN",
        )
        assert_error(
            await ordinary.post(reset_url, headers=first, json={"new_password": reset}),
            403,
            "ORGANIZER_MANAGEMENT_FORBIDDEN",
        )
        assert_error(
            await ordinary.patch(
                password_url,
                headers=first,
                json={"current_password": "wrong-test-password", "new_password": changed},
            ),
            400,
            "INVALID_CURRENT_PASSWORD",
        )
        assert_error(
            await ordinary.patch(
                password_url,
                headers=first,
                json={"current_password": original, "new_password": original},
            ),
            409,
            "PASSWORD_UNCHANGED",
        )
        assert (
            await ordinary.patch(
                password_url,
                headers=first,
                json={"current_password": original, "new_password": changed},
            )
        ).status_code == 204
        for headers in (first, second):
            assert_error(await ordinary.get(f"{AUTH}/me", headers=headers), 401, "UNAUTHORIZED")
        assert_error(await login(ordinary, username, original), 401, "UNAUTHORIZED")

        active = [
            bearer(response)
            for response in await asyncio.gather(
                login(ordinary, username, changed), login(ordinary, username, changed)
            )
        ]
        assert active[0] != active[1]
        reset_response, concurrent_login = await asyncio.gather(
            api.post(reset_url, json={"new_password": reset}), login(ordinary, username, changed)
        )
        assert reset_response.status_code == 204
        if concurrent_login.status_code == 200:
            active.append(bearer(concurrent_login))
        else:
            assert_error(concurrent_login, 401, "UNAUTHORIZED")
        for headers in active:
            assert_error(await ordinary.get(f"{AUTH}/me", headers=headers), 401, "UNAUTHORIZED")
        assert_error(await ordinary.get("/api/v1/students", headers=active[0]), 401, "UNAUTHORIZED")
        assert_error(await login(ordinary, username, changed), 401, "UNAUTHORIZED")

        updated = bearer(await login(ordinary, username, reset))
        assert (
            await ordinary.get(f"{AUTH}/me", headers=updated)
        ).raise_for_status().json() == organizer
        assert (await ordinary.post(f"{AUTH}/logout", headers=updated)).status_code == 204

    assert (await api.get(f"{AUTH}/me")).raise_for_status().json() == manager
