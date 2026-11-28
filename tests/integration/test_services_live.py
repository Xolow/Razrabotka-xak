import asyncio
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from openpyxl import Workbook, load_workbook

pytestmark = pytest.mark.live


async def wait_for(read, done, seconds=35):
    async with asyncio.timeout(seconds):
        while True:
            result = await read()
            if done(result):
                return result
            await asyncio.sleep(0.5)


async def test_auth_revokes_session_and_protects_gateway(base_url, credentials):
    async with httpx.AsyncClient(base_url=base_url, timeout=10) as client:
        rejected = await client.get("/api/v1/students")
        assert rejected.status_code == 401
        assert rejected.json()["error"]["code"] == "UNAUTHORIZED"
        failed = await client.post(
            "/api/v1/auth/login",
            json={
                "username": credentials[0],
                "password": "intentionally wrong",
            },
        )
        assert failed.status_code == 401
        signed = await client.post(
            "/api/v1/auth/login",
            json={
                "username": credentials[0],
                "password": credentials[1],
            },
        )
        token = signed.raise_for_status().json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        assert (await client.get("/api/v1/auth/me")).raise_for_status().json()[
            "role"
        ] == "organizer"
        assert (await client.post("/api/v1/auth/logout")).status_code == 204
        assert (await client.get("/api/v1/students")).status_code == 401
        for name in ("auth", "student", "event", "import", "analytics"):
            assert (await client.get(f"/docs/{name}")).status_code == 200
            assert (await client.get(f"/openapi/{name}.json")).raise_for_status().json()["paths"]


async def test_analytics_reaches_consistent_report_and_worker_exports(api):
    tag = uuid4().hex
    student = (
        (
            await api.post(
                "/api/v1/students",
                json={
                    "external_id": f"T-{tag}",
                    "full_name": "Тестовый участник",
                    "group_name": "ТЕСТ",
                    "contact": "test@example.invalid",
                },
            )
        )
        .raise_for_status()
        .json()
    )
    event = (
        (
            await api.post(
                "/api/v1/events",
                json={
                    "title": f"Тест {tag}",
                    "location": "Учебная аудитория",
                    "organizer": "Тест",
                    "event_datetime": "2020-08-01T14:00:00Z",
                    "capacity": 2,
                },
            )
        )
        .raise_for_status()
        .json()
    )
    registration = (
        (
            await api.post(
                "/api/v1/registrations",
                json={
                    "student_id": student["id"],
                    "event_id": event["id"],
                },
            )
        )
        .raise_for_status()
        .json()
    )
    url = f"/api/v1/analytics/events/{event['id']}"

    pending = await wait_for(
        lambda: api.get(url, params={"as_of": "2020-08-02"}),
        lambda response: (
            response.status_code == 200 and response.json()["unconfirmed_attendance"] == 1
        ),
    )
    assert pending.json()["unconfirmed_participants"][0]["full_name"] == "Тестовый участник"
    future = (await api.get(url, params={"as_of": "2020-07-31"})).raise_for_status().json()
    assert future["unconfirmed_attendance"] is None and future["attendance_rate"] is None
    (await api.post(f"/api/v1/registrations/{registration['id']}/attend")).raise_for_status()
    report = await wait_for(
        lambda: api.get(url, params={"as_of": "2020-08-02"}),
        lambda response: response.status_code == 200 and response.json()["attendance_rate"] == 100,
    )
    assert report.json()["occupied_places"] == 1

    query = {"event_id": event["id"], "as_of": "2020-08-02"}
    direct = await api.get("/api/v1/analytics/export", params=query)
    sheet = load_workbook(BytesIO(direct.raise_for_status().content)).active
    assert sheet["F2"].value == 1
    deferred = await api.get(
        "/api/v1/analytics/export", params=query, headers={"Prefer": "respond-async"}
    )
    assert deferred.status_code == 202
    location = deferred.headers["Location"]
    completed = await wait_for(
        lambda: api.get(location),
        lambda response: response.status_code == 200 and response.json()["status"] != "pending",
    )
    assert completed.json()["status"] == "completed"
    saved = await api.get(f"{location}/download")
    book = load_workbook(BytesIO(saved.raise_for_status().content))
    assert book["Участники"]["B2"].value == "Тестовый участник"


def source_workbook(rows) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "club_students"
    sheet.append(["id_студента", "ФИО", "группа", "контакт"])
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def test_import_reads_valid_rows_reports_errors_and_replays(api):
    test_id = uuid4().hex
    file = source_workbook(
        [
            (test_id, "История импорта", "ТЕСТ", "fixture@example.invalid"),
            (f"{test_id}-invalid", None, "ТЕСТ", "fixture@example.invalid"),
        ]
    )

    async def upload(endpoint):
        return await api.post(
            endpoint, data={"file_type": "students"}, files={"file": ("students.xlsx", file)}
        )

    preview = await upload("/api/v1/imports/preview")
    assert preview.raise_for_status().json()["total_rows"] == 2
    before = (await api.get("/api/v1/students", params={"q": test_id})).raise_for_status().json()
    assert before["total"] == 0

    async def import_file():
        response = await upload("/api/v1/imports")
        assert response.status_code == 202
        url = f"/api/v1/imports/{response.json()['id']}"
        job = await wait_for(
            lambda: api.get(url),
            lambda check: check.raise_for_status().json()["status"] in {"completed", "failed"},
        )
        return url, job.json()

    url, job = await import_file()
    assert (job["status"], job["imported_rows"], job["error_count"]) == ("completed", 1, 1)
    errors = (await api.get(f"{url}/errors")).raise_for_status().json()
    assert errors["items"][0]["row_number"] == 3
    file = await api.get(f"{url}/export-errors")
    assert load_workbook(BytesIO(file.raise_for_status().content)).active.max_row == 2
    file = source_workbook(
        [
            (test_id, "История импорта", "ТЕСТ", "fixture@example.invalid"),
            (f"{test_id}-invalid", None, "ТЕСТ", "fixture@example.invalid"),
        ]
    )
    _, repeated = await import_file()
    assert (repeated["imported_rows"], repeated["duplicate_rows"], repeated["error_count"]) == (
        0,
        1,
        1,
    )
