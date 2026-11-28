import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

pytestmark = pytest.mark.live

EVENTS = "/api/v1/events"
REGISTRATIONS = "/api/v1/registrations"
STUDENTS = "/api/v1/students"


def expect(response, status):
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


async def event(api, capacity):
    return expect(
        await api.post(
            EVENTS,
            json={
                "title": f"Проверка регистрации {uuid4().hex}",
                "event_datetime": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                "location": "Тестовая аудитория",
                "capacity": capacity,
                "organizer": "Тестовая команда",
            },
        ),
        201,
    )["id"]


async def student(api):
    return expect(
        await api.post(
            STUDENTS,
            json={
                "full_name": f"Тестовый участник {uuid4().hex}",
                "group_name": "ТЕСТ",
                "contact": "@test_participant",
            },
        ),
        201,
    )["id"]


async def register(api, event_id, student_id):
    return await api.post(REGISTRATIONS, json={"event_id": event_id, "student_id": student_id})


async def registration_count(api, event_id):
    return expect(await api.get(REGISTRATIONS, params={"event_id": event_id}), 200)["total"]


async def test_capacity_cancel_reregister_attend_and_history(api):
    event_id = await event(api, 2)
    student_id, other_id, next_id = await asyncio.gather(*(student(api) for _ in range(3)))
    registration = expect(await register(api, event_id, student_id), 201)
    expect(await register(api, event_id, other_id), 201)
    assert (
        expect(await register(api, event_id, student_id), 409)["error"]["code"]
        == "DUPLICATE_REGISTRATION"
    )
    assert expect(await register(api, event_id, next_id), 409)["error"]["code"] == "EVENT_FULL"
    error = expect(await api.patch(f"{EVENTS}/{event_id}", json={"capacity": 1}), 409)
    assert error["error"]["code"] == "CAPACITY_BELOW_OCCUPANCY"

    path = f"{REGISTRATIONS}/{registration['id']}"
    cancelled = expect(await api.post(f"{path}/cancel"), 200)
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["cancelled_at"]
    assert expect(await api.post(f"{path}/cancel"), 200) == cancelled
    assert (
        expect(await api.post(f"{path}/attend"), 409)["error"]["code"]
        == "INVALID_STATUS_TRANSITION"
    )
    history = expect(await api.get(f"{path}/history"), 200)
    assert [(row["previous_status"], row["new_status"]) for row in history] == [
        (None, "REGISTERED"),
        ("REGISTERED", "CANCELLED"),
    ]
    assert all(row["actor"] for row in history)
    availability = expect(await api.get(f"{EVENTS}/{event_id}/availability"), 200)
    assert availability["occupied_places"] == availability["available_places"] == 1

    repeated = expect(await register(api, event_id, student_id), 201)
    assert repeated["id"] != registration["id"]
    repeated_path = f"{REGISTRATIONS}/{repeated['id']}"
    attended = expect(await api.post(f"{repeated_path}/attend"), 200)
    assert attended["status"] == "ATTENDED"
    assert attended["attended_at"]
    assert expect(await api.post(f"{repeated_path}/attend"), 200) == attended

    participants = expect(await api.get(f"{EVENTS}/{event_id}/participants"), 200)["items"]
    assert sorted(row["status"] for row in participants) == ["ATTENDED", "REGISTERED"]
    all_participants = expect(
        await api.get(f"{EVENTS}/{event_id}/participants", params={"include_cancelled": True}),
        200,
    )
    assert all_participants["total"] == await registration_count(api, event_id) == 3


@pytest.mark.parametrize(
    ("same_student", "capacity", "conflict"),
    [(False, 1, "EVENT_FULL"), (True, 10, "DUPLICATE_REGISTRATION")],
)
async def test_concurrent_registrations(api, same_student, capacity, conflict):
    event_id = await event(api, capacity)
    if same_student:
        student_ids = [await student(api)] * 10
    else:
        student_ids = await asyncio.gather(*(student(api) for _ in range(10)))

    started = asyncio.Event()

    async def compete(student_id):
        await started.wait()
        return await register(api, event_id, student_id)

    tasks = [asyncio.create_task(compete(student_id)) for student_id in student_ids]
    started.set()
    responses = await asyncio.gather(*tasks)
    assert sorted(response.status_code for response in responses) == [201] + [409] * 9
    assert all(
        response.json()["error"]["code"] == conflict
        for response in responses
        if response.status_code == 409
    )
    assert await registration_count(api, event_id) == 1
    counts = expect(await api.get(f"{EVENTS}/{event_id}/availability"), 200)
    assert counts["occupied_places"] == 1
    assert counts["available_places"] == capacity - 1


async def test_missing_or_archived_student_does_not_change_registration_state(api):
    event_id = await event(api, 1)
    student_id = await student(api)
    assert (
        expect(await register(api, event_id, str(uuid4())), 404)["error"]["code"]
        == "STUDENT_NOT_FOUND"
    )
    assert (
        expect(await register(api, str(uuid4()), student_id), 404)["error"]["code"]
        == "EVENT_NOT_FOUND"
    )

    path = f"{STUDENTS}/{student_id}"
    archived = expect(await api.patch(path, json={"archived": True}), 200)
    assert archived["archived"] is True
    assert (
        expect(await register(api, event_id, student_id), 409)["error"]["code"]
        == "STUDENT_ARCHIVED"
    )
    assert await registration_count(api, event_id) == 0
    assert expect(await api.get(f"{EVENTS}/{event_id}/availability"), 200)["available_places"] == 1

    expect(await api.patch(path, json={"archived": False}), 200)
    assert expect(await register(api, event_id, student_id), 201)["status"] == "REGISTERED"


async def test_public_lists_filter_and_paginate(api):
    student_id = await student(api)
    event_id = await event(api, 4)
    students = expect(
        await api.get(STUDENTS, params={"q": student_id, "group_name": "ТЕСТ", "limit": 1}), 200
    )
    assert students["total"] == 1
    assert [item["id"] for item in students["items"]] == [student_id]
    assert (
        expect(await api.get(STUDENTS, params={"q": student_id, "offset": 1}), 200)["items"] == []
    )
    expect(await api.patch(f"{STUDENTS}/{student_id}", json={"archived": True}), 200)
    assert expect(await api.get(STUDENTS, params={"q": student_id}), 200)["total"] == 0
    assert (
        expect(await api.get(STUDENTS, params={"q": student_id, "include_archived": True}), 200)[
            "total"
        ]
        == 1
    )
    record = expect(await api.get(f"{EVENTS}/{event_id}"), 200)
    result = expect(await api.get(EVENTS, params={"q": record["title"], "limit": 1}), 200)
    assert result["total"] == 1
    assert result["items"] == [record]
