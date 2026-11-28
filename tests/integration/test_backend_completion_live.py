import asyncio
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook

pytestmark = pytest.mark.live


def result(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


async def wait_for_value(api, url, field, expected):
    async with asyncio.timeout(20):
        while True:
            response = await api.get(url)
            if response.status_code == 200 and response.json().get(field) == expected:
                return response.json()
            await asyncio.sleep(0.3)


async def add_student(api):
    return result(
        await api.post(
            "/api/v1/students",
            json={
                "full_name": "Исторический участник теста",
                "group_name": "ТЕСТ",
                "contact": "fixture@example.invalid",
            },
        ),
        201,
    )


async def test_attendance_closure_reopening_correction_and_history(api):
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    event = result(
        await api.post(
            "/api/v1/events",
            json={
                "title": f"Посещаемость {uuid4().hex}",
                "location": "Аудитория",
                "organizer": "Организатор теста",
                "event_datetime": future,
                "capacity": 3,
            },
        ),
        201,
    )
    event_url = f"/api/v1/events/{event['id']}"
    analytics_url = f"/api/v1/analytics/events/{event['id']}"
    participant = await add_student(api)
    registration = result(
        await api.post(
            "/api/v1/registrations",
            json={
                "event_id": event["id"],
                "student_id": participant["id"],
            },
        ),
        201,
    )
    registration_url = f"/api/v1/registrations/{registration['id']}"
    assert (
        result(await api.post(f"{registration_url}/attend"), 409)["error"]["code"]
        == "EVENT_NOT_STARTED"
    )
    assert (
        result(await api.post(f"{event_url}/attendance/close"), 409)["error"]["code"]
        == "EVENT_NOT_STARTED"
    )

    result(await api.patch(event_url, json={"event_datetime": past}))
    absent = await add_student(api)
    before = result(
        await api.post(
            "/api/v1/registrations",
            json={
                "event_id": event["id"],
                "student_id": absent["id"],
            },
        ),
        201,
    )["updated_at"]
    attended = result(await api.post(f"{registration_url}/attend"))
    assert attended["status"] == "ATTENDED"
    closed = result(
        await api.post(f"{event_url}/attendance/close", json={"reason": "Список сверен"})
    )
    assert closed["attendance_closed_at"]
    assert (
        result(await api.post(f"{event_url}/attendance/close"))["attendance_closed_at"]
        == closed["attendance_closed_at"]
    )
    assert (
        result(
            await api.post(
                f"{registration_url}/undo-attendance", json={"reason": "Ошибочная отметка"}
            ),
            409,
        )["error"]["code"]
        == "ATTENDANCE_CLOSED"
    )
    assert (
        await api.post(
            "/api/v1/registrations",
            json={
                "event_id": event["id"],
                "student_id": (await add_student(api))["id"],
            },
        )
    ).status_code == 409

    projected = await wait_for_value(api, analytics_url, "no_show", 1)
    assert projected["attended"] == 1
    assert projected["unconfirmed_attendance"] == 0

    closed_report = result(
        await api.get(analytics_url, params={"history_at": closed["attendance_closed_at"]})
    )
    assert closed_report["attended"] == 1
    assert closed_report["no_show"] == 1
    assert closed_report["no_show_participants"][0]["student_id"] == absent["id"]
    assert closed_report["unconfirmed_attendance"] == 0
    earlier = result(await api.get(analytics_url, params={"history_at": before}))
    assert earlier["attended"] == 0
    assert earlier["attendance_closed_at"] is None
    assert earlier["unconfirmed_attendance"] == 2
    assert earlier["unknown_registrations"] == 0

    reopened = result(
        await api.post(f"{event_url}/attendance/reopen", json={"reason": "Исправление"})
    )
    assert reopened["attendance_closed_at"] is None
    corrected = result(
        await api.post(
            f"{registration_url}/undo-attendance", json={"reason": "Студент отсутствовал"}
        )
    )
    assert corrected["status"] == "REGISTERED"
    assert corrected["attended_at"] is None
    entries = result(await api.get(f"{registration_url}/history"))
    assert entries[-1]["reason"] == "Студент отсутствовал"
    assert entries[-1]["previous_status"] == "ATTENDED"
    assert entries[-1]["new_status"] == "REGISTERED"
    audit = result(await api.get(f"{event_url}/attendance/history"))
    assert [item["action"] for item in audit] == ["CLOSED", "REOPENED"]

    after = result(await api.get(analytics_url, params={"history_at": corrected["updated_at"]}))
    assert after["attended"] == 0 and after["unconfirmed_attendance"] == 2
    assert (
        result(await api.get(analytics_url, params={"history_at": closed["attendance_closed_at"]}))[
            "attended"
        ]
        == 1
    )
    export = await api.get(
        "/api/v1/analytics/export",
        params={
            "event_id": event["id"],
            "history_at": closed["attendance_closed_at"],
        },
    )
    book = load_workbook(BytesIO(export.raise_for_status().content))
    assert book["Мероприятия"]["F2"].value == 1
    assert book["Неявки"].max_row == 2

    response = await api.get(
        "/api/v1/analytics/export",
        params={"event_id": event["id"], "history_at": closed["attendance_closed_at"]},
        headers={"Prefer": "respond-async"},
    )
    job = result(response, 202)
    assert job["history_at"]
    location = response.headers["Location"]
    await wait_for_value(api, location, "status", "completed")
    deferred = await api.get(f"{location}/download")
    assert (
        load_workbook(BytesIO(deferred.raise_for_status().content))["Мероприятия"]["F2"].value == 1
    )
    assert (await api.get(analytics_url, params={"history_at": future})).status_code == 422
