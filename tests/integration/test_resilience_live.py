import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RESILIENCE_COMPOSE_PROJECT") != "studentclub-resilience",
        reason="Требуется отдельный тестовый Compose проект studentclub-resilience",
    ),
]

ROOT_EVENTS = "/api/v1/events"
ROOT_REGS = "/api/v1/registrations"
ROOT_ANALYTICS = "/api/v1/analytics/events"

REPUBLISH = """
import asyncio
from uuid import uuid4
from sys import argv

import aio_pika
from sqlalchemy import select

from club.broker import declare_events, publish_event
from club.config import Settings
from club.db import Database
from club.outbox import Outbox

async def main():
    settings = Settings(service="event")
    database = Database(settings.database_url)
    async with database.sessions() as session:
        original = (await session.scalars(
            select(Outbox).where(
                Outbox.type == "registration.created",
                Outbox.payload["id"].astext == argv[1],
            )
        )).one()
    await database.engine.dispose()
    envelope = {
        "id": str(original.id), "type": original.type, "version": original.version,
        "created_at": original.created_at.isoformat(), "payload": original.payload,
    }
    distinct_id = str(uuid4())
    connection = await aio_pika.connect(settings.rabbitmq_url, timeout=5)
    async with connection:
        exchange, _ = await declare_events(await connection.channel(publisher_confirms=True))
        for message in (envelope, envelope, {**envelope, "id": distinct_id}):
            assert await publish_event(exchange, message)
    print(envelope["id"], distinct_id)

asyncio.run(main())
"""


async def compose(*arguments):
    result = await asyncio.to_thread(
        subprocess.run,
        ["docker", "compose", "--parallel", "1", "-p", "studentclub-resilience", *arguments],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


async def query(database, statement):
    return await compose(
        "exec",
        "-T",
        "postgres",
        "psql",
        "--no-psqlrc",
        "-Atq",
        "-U",
        "postgres",
        "-d",
        database,
        "-c",
        statement,
    )


def response_body(response, status):
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


async def wait_until(predicate, max_seconds=40):
    async with asyncio.timeout(max_seconds):
        while not await predicate():
            await asyncio.sleep(0.5)


async def report_matches(api, event_id, *, active, cancelled=0):
    response = await api.get(f"{ROOT_ANALYTICS}/{event_id}")
    if response.status_code != 200:
        return False
    payload = response.json()
    ids = [row["id"] for row in payload["participants"]]
    return (
        payload["active_registrations"] == active
        and payload["cancelled"] == cancelled
        and len(ids) == len(set(ids)) == active
    )


async def new_events_and_students(api):
    event = response_body(
        await api.post(
            ROOT_EVENTS,
            json={
                "title": f"Сценарий восстановления {uuid4().hex}",
                "event_datetime": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                "location": "Тестовая аудитория",
                "capacity": 3,
                "organizer": "Тестовая команда",
            },
        ),
        201,
    )
    students = []
    for _ in range(2):
        student = response_body(
            await api.post(
                "/api/v1/students",
                json={
                    "full_name": f"Тестовый участник {uuid4().hex}",
                    "group_name": "ТЕСТ",
                    "contact": "@resilience_test",
                },
            ),
            201,
        )
        students.append(student["id"])
    return event["id"], students


async def register(api, event_id, student_id):
    return response_body(
        await api.post(ROOT_REGS, json={"event_id": event_id, "student_id": student_id}),
        201,
    )


async def wait_published(registration_id):
    registration_id = UUID(registration_id)

    async def published():
        return (
            await query(
                "club_event",
                "SELECT count(*) FROM outbox_events "
                f"WHERE type = 'registration.created' AND payload->>'id' = '{registration_id}' "
                "AND published_at IS NOT NULL;",
            )
            == "1"
        )

    await wait_until(published)


@pytest.fixture(autouse=True)
async def verify_resilience_project(base_url):
    gateway = await compose("port", "gateway", "80")
    port = int(gateway.rsplit(":", 1)[-1])
    host = urlsplit(base_url)
    assert host.hostname in {"127.0.0.1", "localhost"} and host.port == port


async def test_registration_outages_and_analytics_replay(api):
    event_id, students = await new_events_and_students(api)
    await wait_until(lambda: report_matches(api, event_id, active=0))

    try:
        await compose("stop", "rabbitmq")
        first = await register(api, event_id, students[0])
        registration_id = UUID(first["id"])
        assert (
            await query(
                "club_event",
                "SELECT count(*) FROM outbox_events "
                f"WHERE type = 'registration.created' AND payload->>'id' = '{registration_id}' "
                "AND published_at IS NULL;",
            )
            == "1"
        )
    finally:
        await compose("start", "rabbitmq")
    await wait_published(first["id"])
    await wait_until(lambda: report_matches(api, event_id, active=1))

    try:
        await compose("stop", "analytics")
        second = await register(api, event_id, students[1])
        assert (await api.get(f"{ROOT_ANALYTICS}/{event_id}")).status_code == 503
        availability = response_body(await api.get(f"{ROOT_EVENTS}/{event_id}/availability"), 200)
        assert availability["occupied_places"] == 2
        await wait_published(second["id"])
    finally:
        await compose("start", "analytics")
    await wait_until(lambda: report_matches(api, event_id, active=2))

    response_body(await api.post(f"{ROOT_REGS}/{second['id']}/cancel"), 200)
    await wait_until(lambda: report_matches(api, event_id, active=1, cancelled=1))

    republished = await compose("exec", "-T", "event", "python", "-c", REPUBLISH, second["id"])
    original_id, stale_id = map(UUID, republished.split())

    async def replay_processed():
        return (
            await query(
                "club_analytics",
                f"SELECT count(*) FROM processed_events WHERE id IN ('{original_id}', '{stale_id}');",
            )
            == "2"
        )

    await wait_until(replay_processed)
    assert await report_matches(api, event_id, active=1, cancelled=1)
