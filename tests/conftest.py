import os
from collections.abc import AsyncIterator

import httpx
import pytest


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.getenv("BASE_URL", "http://localhost:8080")


@pytest.fixture(scope="session")
def credentials() -> tuple[str, str]:
    password = os.getenv("DEMO_PASSWORD")
    if not password:
        pytest.fail("Задайте DEMO_PASSWORD из .env перед запуском live-тестов")
    return os.getenv("DEMO_USERNAME", "organizer"), password


@pytest.fixture
async def api(base_url: str, credentials: tuple[str, str]) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=base_url, timeout=15) as client:
        token = (
            (
                await client.post(
                    "/api/v1/auth/login",
                    json={
                        "username": credentials[0],
                        "password": credentials[1],
                    },
                )
            )
            .raise_for_status()
            .json()["access_token"]
        )
        client.headers["Authorization"] = f"Bearer {token}"
        yield client
        await client.post("/api/v1/auth/logout")
