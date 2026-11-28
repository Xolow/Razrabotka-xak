import asyncio
from datetime import UTC, datetime, timedelta
from time import time_ns
from uuid import uuid4

import pytest

pytestmark = pytest.mark.live


def payload(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


async def test_automatic_ids_under_concurrency_and_after_an_explicit_id(api):
    known = time_ns() // 1_000_000
    shared_fields = {
        "full_name": "Автонумерация",
        "group_name": "ТЕСТ-ID",
        "contact": "fixture@example.invalid",
    }
    explicit = f"СТ-{known}"
    assert (
        payload(
            await api.post(
                "/api/v1/students",
                json={
                    **shared_fields,
                    "external_id": explicit,
                },
            ),
            201,
        )["external_id"]
        == explicit
    )
    created = await asyncio.gather(
        *(api.post("/api/v1/students", json=shared_fields) for _ in range(5))
    )
    identifiers = {payload(response, 201)["external_id"] for response in created}
    assert len(identifiers) == 5
    assert all(
        identifier.startswith("СТ-") and int(identifier[3:]) > known for identifier in identifiers
    )


async def test_registration_references_ids_history_and_student_deletion(api):
    unique_name = f"Тестовое имя Фамилия Отчество {uuid4().hex}"
    student = payload(
        await api.post(
            "/api/v1/students",
            json={
                "full_name": unique_name,
                "group_name": "ТЕСТ-АРХИВ",
                "contact": "fixture@example.invalid",
            },
        ),
        201,
    )
    event = payload(
        await api.post(
            "/api/v1/events",
            json={
                "title": "Мероприятие для проверки связей",
                "event_datetime": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                "location": "Учебная аудитория",
                "organizer": "Тест",
                "capacity": 2,
            },
        ),
        201,
    )
    assert student["external_id"].startswith("СТ-")
    assert event["external_id"].startswith("МП-")

    registration = payload(
        await api.post(
            "/api/v1/registrations",
            json={
                "student_id": student["id"],
                "event_id": event["id"],
            },
        ),
        201,
    )
    assert registration["external_id"].startswith("РЕГ-")
    detail = f"/api/v1/registrations/{registration['id']}"
    assert (await api.delete(f"/api/v1/students/{student['id']}")).status_code == 204
    assert (await api.delete(f"/api/v1/students/{student['id']}")).status_code == 204
    assert payload(await api.get("/api/v1/students", params={"q": unique_name}))["total"] == 0
    archived = payload(
        await api.get(
            "/api/v1/students",
            params={
                "q": unique_name,
                "include_archived": True,
            },
        )
    )
    assert [item["id"] for item in archived["items"] if item["archived"]] == [student["id"]]
    rejected = payload(
        await api.post(
            "/api/v1/registrations",
            json={
                "student_id": student["id"],
                "event_id": event["id"],
            },
        ),
        409,
    )
    assert rejected["error"]["code"] == "STUDENT_ARCHIVED"

    listing = payload(await api.get("/api/v1/registrations", params={"event_id": event["id"]}))
    participants = payload(await api.get(f"/api/v1/events/{event['id']}/participants"))
    for record in (payload(await api.get(detail)), listing["items"][0], participants["items"][0]):
        assert record["id"] == registration["id"]
        assert record["student"] == {
            "id": student["id"],
            "external_id": student["external_id"],
            "full_name": unique_name,
            "group_name": student["group_name"],
        }
        assert record["event"] == {
            "id": event["id"],
            "external_id": event["external_id"],
            "title": event["title"],
        }
    history = payload(await api.get(f"{detail}/history"))
    assert [entry["new_status"] for entry in history] == ["REGISTERED"]


@pytest.mark.parametrize(
    ("path", "arguments"),
    [
        ("/api/v1/students", {"json": {"full_name": " ", "group_name": "ТЕСТ", "contact": "Тест"}}),
        ("/api/v1/students", {"json": {"full_name": "Тест", "group_name": "ТЕСТ"}}),
        (
            "/api/v1/events",
            {"json": {"title": "Тест", "location": "Тест", "organizer": "Тест", "capacity": 1}},
        ),
        (
            "/api/v1/events",
            {
                "json": {
                    "title": "Тест",
                    "location": "Тест",
                    "organizer": "Тест",
                    "capacity": 0,
                    "event_datetime": "2026-11-28T18:00:00+03:00",
                }
            },
        ),
        ("/api/v1/registrations", {"json": {"student_id": str(uuid4())}}),
        ("/api/v1/imports", {"data": {"file_type": "students"}}),
        ("/api/v1/auth/login", {"json": {"username": " ", "password": "Тест"}}),
    ],
)
async def test_required_fields_rejected_by_api(api, path, arguments):
    assert payload(await api.post(path, **arguments), 422)["error"]["code"] == "VALIDATION_ERROR"
