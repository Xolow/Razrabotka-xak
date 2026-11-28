import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from openpyxl import load_workbook

pytestmark = [pytest.mark.live, pytest.mark.jury]

IMPORTS = "/api/v1/imports"
EVENTS = "/api/v1/events"
STUDENTS = "/api/v1/students"
REGISTRATIONS = "/api/v1/registrations"
ANALYTICS = "/api/v1/analytics"
AS_OF = "2026-11-29T00:00:00+03:00"
UPLOADS = (
    ("students", "Студенты", 30, 30),
    ("events", "Мероприятия", 6, 6),
    ("registrations", "Заявки", 40, 37),
)
DUPLICATES = (
    ("РЕГ-028", "РЕГ-021", "МП-004", 6),
    ("РЕГ-034", "РЕГ-029", "МП-005", 5),
    ("РЕГ-039", "РЕГ-036", "МП-006", 2),
)
NO_SHOWS = (
    ("РЕГ-005", "МП-001", 5),
    ("РЕГ-013", "МП-002", 4),
    ("РЕГ-018", "МП-003", 4),
)
CANCELLED = (
    "РЕГ-003",
    "РЕГ-007",
    "РЕГ-011",
    "РЕГ-017",
    "РЕГ-022",
    "РЕГ-032",
    "РЕГ-038",
    "РЕГ-040",
)
JURY_CASES = [
    *((bad,) for bad, _winner, _event, _occupied in DUPLICATES),
    *((record,) for record, _event, _attended in NO_SHOWS),
    ("РЕГ-022", "РЕГ-027"),
    ("РЕГ-036", "РЕГ-037", "РЕГ-038", "РЕГ-040"),
    CANCELLED,
]
EXPECTED_DASHBOARD = {
    "students": 30,
    "events": 6,
    "active_registrations": 29,
    "attended": 13,
    "cancelled": 8,
}


@dataclass
class OriginalData:
    events: dict
    registrations: dict
    spreadsheet_rows: dict[str, int]
    import_errors: dict
    dashboard: dict
    reports: dict


def read_result(response, status=200):
    assert response.status_code == status, (
        f"{response.request.url.path}: HTTP {response.status_code}"
    )
    return response.json()


def source_file(directory: Path, stem: str) -> Path:
    for suffix in (".xlsx", " (1).xlsx"):
        path = directory / f"{stem}{suffix}"
        if path.is_file():
            return path
    pytest.fail(f"В JURY_SOURCE_DIR отсутствует книга {stem}.xlsx")


def workbook_rows(path: Path, sheet_name: str) -> list[tuple]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        assert sheet_name in workbook.sheetnames
        rows = iter(workbook[sheet_name].values)
        next(rows)
        return list(rows)
    finally:
        workbook.close()


def wait_for(callback, condition, description):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        value = callback()
        if condition(value):
            return value
        time.sleep(0.25)
    pytest.fail(f"Не дождались результата проверки: {description}")


@pytest.fixture(scope="module")
def original(base_url, credentials):
    raw_directory = os.getenv("JURY_SOURCE_DIR")
    if not raw_directory:
        pytest.skip("Укажите JURY_SOURCE_DIR для проверки на оригинальных книгах жюри")
    directory = Path(raw_directory).expanduser()
    paths = {kind: source_file(directory, name) for kind, name, _total, _valid in UPLOADS}
    jury = workbook_rows(source_file(directory, "ДЛЯ ЖЮРИ_Ошибки"), "club_problems")
    assert [tuple(re.findall(r"РЕГ-\d{3}", row[0])) for row in jury] == JURY_CASES
    source_registrations = workbook_rows(paths["registrations"], "club_registrations")
    rows_by_id = {row[0]: number for number, row in enumerate(source_registrations, 2)}

    with httpx.Client(base_url=base_url, timeout=15) as session:
        username, password = credentials
        login = {"username": username, "password": password}
        token = read_result(session.post("/api/v1/auth/login", json=login))["access_token"]
        session.headers["Authorization"] = f"Bearer {token}"
        for route in (STUDENTS, EVENTS, REGISTRATIONS, IMPORTS):
            count = read_result(session.get(route, params={"limit": 1}))["total"]
            if count:
                pytest.fail(
                    "Проверка жюри загружает исходные данные. Запустите чистый Compose-проект."
                )
        for kind, _stem, total, valid in UPLOADS:
            data = {"file_type": kind}
            with paths[kind].open("rb") as file:
                files = {"file": (paths[kind].name, file)}
                job = read_result(session.post(IMPORTS, data=data, files=files), 202)
            job_id = job["id"]
            job = wait_for(
                lambda identity=job_id: read_result(session.get(f"{IMPORTS}/{identity}")),
                lambda item: item["status"] in {"completed", "failed"},
                f"импорт {kind}",
            )
            assert job["status"] == "completed", job["failure_reason"]
            assert (job["total_rows"], job["processed_rows"], job["imported_rows"]) == (
                total,
                total,
                valid,
            )
            assert job["error_count"] == total - valid
            assert job["duplicate_rows"] == 0

        errors = read_result(session.get(f"{IMPORTS}/{job['id']}/errors"))["items"]
        errors_export = session.get(f"{IMPORTS}/{job['id']}/export-errors")
        assert errors_export.is_success
        book = load_workbook(BytesIO(errors_export.content), read_only=True, data_only=True)
        try:
            exported = list(book.active.values)[1:]
            assert [(row[0], row[1], row[3], row[4]) for row in exported] == [
                (
                    item["row_number"],
                    item["code"],
                    item["external_id"],
                    item["conflicting_external_id"],
                )
                for item in errors
            ]
        finally:
            book.close()

        all_events = read_result(session.get(EVENTS))["items"]
        events = {item["external_id"]: item for item in all_events}
        for event_id, _title, schedule, _location, capacity, _organizer in workbook_rows(
            paths["events"], "club_events"
        ):
            saved = events[event_id]
            assert (
                datetime.fromisoformat(saved["event_datetime"])
                .astimezone(datetime.fromisoformat(AS_OF).tzinfo)
                .replace(tzinfo=None)
                == schedule
            )
            assert saved["capacity"] == capacity
        records = read_result(session.get(REGISTRATIONS))["items"]
        students = read_result(session.get(STUDENTS))["items"]
        student_ids = {row["external_id"]: row["id"] for row in students}
        statuses = {"Зарегистрирован": "REGISTERED", "Посетил": "ATTENDED", "Отменён": "CANCELLED"}
        rejected = {item["external_id"] for item in errors}
        assert {
            row["external_id"]: (row["event_id"], row["student_id"], row["status"])
            for row in records
        } == {
            identity: (events[event]["id"], student_ids[student], statuses[status])
            for identity, student, _name, event, _title, status in source_registrations
            if identity not in rejected
        }
        assert len(records) == 37
        dashboard = wait_for(
            lambda: read_result(session.get(ANALYTICS + "/dashboard")),
            lambda item: item == EXPECTED_DASHBOARD,
            "обновление аналитической проекции",
        )
        reports = wait_for(
            lambda: read_result(session.get(ANALYTICS + "/events", params={"as_of": AS_OF})),
            lambda item: item["total"] == 6,
            "сводный отчёт по мероприятиям",
        )
    return OriginalData(
        events=events,
        registrations={item["external_id"]: item for item in records},
        spreadsheet_rows=rows_by_id,
        import_errors={item["external_id"]: item for item in errors},
        dashboard=dashboard,
        reports={item["external_id"]: item for item in reports["items"]},
    )


async def availability(api, event_id):
    result = read_result(await api.get(f"{EVENTS}/{event_id}/availability"))
    return result["capacity"], result["occupied_places"], result["available_places"]


async def register(api, event_id, student_id):
    return await api.post(REGISTRATIONS, json={"event_id": event_id, "student_id": student_id})


@pytest.mark.parametrize(("duplicate", "winner", "event_ref", "occupied"), DUPLICATES)
async def test_jury_active_duplicate(api, original, duplicate, winner, event_ref, occupied):
    issue = original.import_errors[duplicate]
    assert len(original.import_errors) == 3
    assert issue["code"] == "DUPLICATE_REGISTRATION"
    assert issue["row_number"] == original.spreadsheet_rows[duplicate]
    assert issue["conflicting_external_id"] == winner
    assert duplicate not in original.registrations
    accepted = original.registrations[winner]
    assert accepted["status"] in {"REGISTERED", "ATTENDED"}
    event = original.events[event_ref]
    assert event["id"] == accepted["event_id"]
    assert await availability(api, event["id"]) == (
        event["capacity"],
        occupied,
        event["capacity"] - occupied,
    )


@pytest.mark.parametrize(("record_ref", "event_ref", "attended"), NO_SHOWS)
async def test_jury_unconfirmed_attendance(api, original, record_ref, event_ref, attended):
    expected_record = original.registrations[record_ref]
    event_id = original.events[event_ref]["id"]
    record = read_result(await api.get(f"{REGISTRATIONS}/{expected_record['id']}"))
    assert record["status"] == "REGISTERED"
    assert record["attended_at"] is None
    assert record["registered_at"] is None
    detail = read_result(await api.get(f"{ANALYTICS}/events/{event_id}", params={"as_of": AS_OF}))
    assert detail["attended"] == attended
    assert detail["unconfirmed_attendance"] == 1
    assert {row["id"] for row in detail["unconfirmed_participants"]} == {record["id"]}
    history = read_result(await api.get(f"{REGISTRATIONS}/{record['id']}/history"))
    assert history == []


async def test_jury_cancelled_then_registered_again(api, original):
    old = original.registrations["РЕГ-022"]
    renewed = original.registrations["РЕГ-027"]
    assert old["student_id"] == renewed["student_id"]
    assert old["event_id"] == renewed["event_id"]
    query = {"event_id": old["event_id"], "student_id": old["student_id"]}
    history = read_result(await api.get(REGISTRATIONS, params=query))
    assert [
        (key, status)
        for key, status in sorted(
            (item["external_id"], item["status"]) for item in history["items"]
        )
    ] == [("РЕГ-022", "CANCELLED"), ("РЕГ-027", "REGISTERED")]
    active = read_result(await api.get(f"{EVENTS}/{old['event_id']}/participants"))
    assert [item["id"] for item in active["items"] if item["student_id"] == old["student_id"]] == [
        renewed["id"]
    ]


async def test_jury_chess_capacity_and_full_lifecycle(api, original):
    chess = original.events["МП-006"]
    roster = read_result(
        await api.get(f"{EVENTS}/{chess['id']}/participants", params={"include_cancelled": True})
    )["items"]
    assert {item["external_id"]: item["status"] for item in roster} == {
        "РЕГ-036": "REGISTERED",
        "РЕГ-037": "REGISTERED",
        "РЕГ-038": "CANCELLED",
        "РЕГ-040": "CANCELLED",
    }
    assert await availability(api, chess["id"]) == (2, 2, 0)
    # Reproduce operations in a separate event so the authentic roster stays available to other cases.
    clone = read_result(
        await api.post(
            EVENTS,
            json={
                "title": f"Проверка вместимости {uuid4().hex}",
                "event_datetime": chess["event_datetime"],
                "location": "Тестовый зал",
                "capacity": chess["capacity"],
                "organizer": "Тестовая команда",
            },
        ),
        201,
    )
    event_id = clone["id"]
    a, b, c, d = [
        original.registrations[ref]["student_id"]
        for ref in ("РЕГ-036", "РЕГ-037", "РЕГ-038", "РЕГ-040")
    ]
    first = read_result(await register(api, event_id, a), 201)
    read_result(await register(api, event_id, b), 201)
    assert await availability(api, event_id) == (2, 2, 0)
    assert read_result(await register(api, event_id, c), 409)["error"]["code"] == "EVENT_FULL"
    cancellation = read_result(await api.post(f"{REGISTRATIONS}/{first['id']}/cancel"))
    assert cancellation["status"] == "CANCELLED"
    assert cancellation["cancelled_at"]
    assert await availability(api, event_id) == (2, 1, 1)
    read_result(await register(api, event_id, c), 201)
    assert await availability(api, event_id) == (2, 2, 0)
    assert read_result(await register(api, event_id, d), 409)["error"]["code"] == "EVENT_FULL"
    read_result(await api.patch(f"{EVENTS}/{event_id}", json={"capacity": 3}))
    read_result(await register(api, event_id, d), 201)
    assert await availability(api, event_id) == (3, 3, 0)


async def test_jury_all_cancellations_preserved(api, original):
    records = read_result(await api.get(REGISTRATIONS, params={"status": "CANCELLED"}))["items"]
    source_events = {event["id"] for event in original.events.values()}
    authoritatively_cancelled = {
        item["external_id"]: item for item in records if item["event_id"] in source_events
    }
    assert set(authoritatively_cancelled) == set(CANCELLED)
    for key in CANCELLED:
        row = authoritatively_cancelled[key]
        assert row["cancelled_at"] is None
        assert row["registered_at"] is None
        assert row["attended_at"] is None
        assert read_result(await api.get(f"{REGISTRATIONS}/{row['id']}/history")) == []
        assert original.registrations[key]["status"] == "CANCELLED"


def test_jury_aggregate_report(original):
    assert original.dashboard == EXPECTED_DASHBOARD
    actual = {
        key: (
            row["active_registrations"],
            row["attended"],
            row["cancelled"],
            row["available_places"],
        )
        for key, row in original.reports.items()
    }
    assert actual == {
        "МП-001": (6, 5, 2, 54),
        "МП-002": (5, 4, 1, 11),
        "МП-003": (5, 4, 1, 10),
        "МП-004": (6, 0, 1, 24),
        "МП-005": (5, 0, 1, 35),
        "МП-006": (2, 0, 2, 0),
    }
