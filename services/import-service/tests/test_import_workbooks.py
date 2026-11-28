from datetime import datetime
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from import_service.main import errors_xlsx
from import_service.models import ImportError as RecordedError
from import_service.processing import Preview, SourceAPI
from import_service.storage import save_source, source_path
from import_service.workbook import InvalidWorkbook, read_workbook
from openpyxl import Workbook, load_workbook

ZONE = ZoneInfo("Europe/Moscow")
EVENT_HEADERS = (
    "id_мероприятия",
    "название",
    "дата_и_время",
    "площадка",
    "вместимость",
    "ответственный",
)
REGISTRATION_HEADERS = ("id_регистрации", "id_студента", "id_мероприятия", "статус")


def xlsx(*rows, title="Sheet"):
    workbook = Workbook()
    workbook.active.title = title
    for row in rows:
        workbook.active.append(row)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def test_dates_and_capacity_validation_preserve_row_numbers():
    workbook = xlsx(
        EVENT_HEADERS,
        (" EV-1 ", "  Учебный  семинар ", datetime(2026, 10, 2, 18), "Зал", 2, "Совет"),
        ("EV-2", "Турнир", "31.02.2026 12:00", "Зал", 0, "Совет"),
        (None,),
        ("EV-3", "Турнир", "04.11.2026 10:00", "Зал", "=1+1", "Совет"),
        ("EV-4", "Турнир", "05.11.2026 10:00", "Зал", -1, "Совет"),
    )
    rows = read_workbook(workbook, "events", ZONE)
    assert [row.number for row in rows] == [2, 3, 5, 6]
    assert rows[0].values == {
        "external_id": "EV-1",
        "title": "Учебный семинар",
        "event_datetime": "2026-10-02T18:00:00+03:00",
        "location": "Зал",
        "capacity": 2,
        "organizer": "Совет",
    }
    assert [row.issue.external_id for row in rows[1:]] == ["EV-2", "EV-3", "EV-4"]
    assert all(row.issue.code == "VALIDATION_ERROR" for row in rows[1:])


def test_wrong_file_type_and_duplicate_header_are_structural_failures():
    with pytest.raises(InvalidWorkbook, match="id_студента"):
        read_workbook(xlsx(EVENT_HEADERS), "students", ZONE)
    with pytest.raises(InvalidWorkbook, match="встречается несколько раз"):
        read_workbook(xlsx((*EVENT_HEADERS, "capacity")), "events", ZONE)
    with pytest.raises(InvalidWorkbook, match="повреждён"):
        read_workbook(BytesIO(b"not xlsx"), "events", ZONE)


def test_missing_historical_dates_are_unset_and_contradictory_dates_are_rejected():
    rows = read_workbook(
        xlsx(
            (*REGISTRATION_HEADERS, "дата_регистрации", "дата_отмены"),
            ("R-1", "S-1", "E-1", "Отменён"),
            ("R-2", "S-1", "E-1", "Посетил", None, "15.10.2026 11:05"),
            ("R-3", "S-1", "E-1", "Отменён", "15.10.2026 11:06", "15.10.2026 11:05"),
        ),
        "registrations",
        ZONE,
    )
    assert rows[0].values["status"] == "CANCELLED"
    assert "cancelled_at" not in rows[0].values
    assert "registered_at" not in rows[0].values
    assert rows[1].issue.code == rows[2].issue.code == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_preview_preserves_cancelled_rows_prioritizes_duplicates_and_checks_references():
    def upstream(request):
        assert request.method == "GET"
        path = request.url.path
        if "/students/by-external/" in path:
            external_id = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"id": external_id, "full_name": "Студент Тестов"})
        if "/events/by-external/" in path:
            return httpx.Response(200, json={"id": "E-1", "title": "Квиз", "capacity": 2})
        if path == "/internal/events/E-1/registrations":
            return httpx.Response(
                200,
                json={
                    "items": [{"student_id": "S-0", "status": "REGISTERED", "external_id": None}],
                    "total": 1,
                },
            )
        if path == "/internal/registrations/by-external/R-7":
            return httpx.Response(
                200,
                json={
                    "external_id": "R-7",
                    "student_id": "S-1",
                    "event_id": "E-other",
                    "status": "REGISTERED",
                },
            )
        return httpx.Response(404)

    rows = read_workbook(
        xlsx(
            (*REGISTRATION_HEADERS, "ФИО_студента"),
            ("R-1", "S-1", "E-1", "Отменён"),
            ("R-2", "S-1", "E-1", "Зарегистрирован", " студент   тестов "),
            ("R-2", "S-1", "E-1", "Зарегистрирован"),
            ("R-3", "S-1", "E-1", "Посетил"),
            ("R-4", "S-2", "E-1", "Зарегистрирован"),
            ("R-5", "S-2", "E-1", "Отменён"),
            ("R-6", "S-2", "E-1", "Отменён", "Имя из другой строки"),
            ("R-7", "S-1", "E-1", "Зарегистрирован"),
        ),
        "registrations",
        ZONE,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        preview = Preview(SourceAPI(client, "http://students", "http://events"), "registrations")
        results = [await preview.evaluate(row) for row in rows]
    assert [result.status for result in results] == [
        "valid",
        "valid",
        "duplicate",
        "error",
        "error",
        "valid",
        "error",
        "error",
    ]
    issues = [result.issue for result in results if result.issue]
    assert [issue.code for issue in issues] == [
        "DUPLICATE_REGISTRATION",
        "EVENT_FULL",
        "REFERENCE_MISMATCH",
        "EXTERNAL_ID_CONFLICT",
    ]
    assert issues[0].conflicting_external_id == "R-2"


def test_export_stores_user_text_without_formulas():
    raw = errors_xlsx(
        [
            RecordedError(
                row_number=2,
                code="EXTERNAL_ID_CONFLICT",
                message="Есть другая запись",
                external_id="=2+2",
                conflicting_external_id="+123",
            )
        ]
    )
    sheet = load_workbook(BytesIO(raw), read_only=True).active
    rows = list(sheet.rows)
    assert rows[1][0].value == 2
    assert rows[1][3].value == "=2+2"
    assert rows[1][3].data_type == rows[1][4].data_type == "s"


def test_save_uses_only_generated_identifier_and_rejects_overwrite(tmp_path):
    identity = uuid4()
    save_source(tmp_path, identity, b"content")
    path = source_path(tmp_path, identity)
    assert path.read_bytes() == b"content"
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        save_source(tmp_path, identity, b"replacement")
    assert path.read_bytes() == b"content"


def test_preview_distinguishes_manual_records_and_edited_historical_imports():
    from hashlib import sha256

    from import_service.processing import equivalent

    payload = {
        "event_datetime": "2026-10-02T18:00:00+03:00",
        "external_id": "E-1",
        "title": "Семинар",
    }
    canonical = '{"event_datetime":"2026-10-02T15:00:00Z","external_id":"E-1","title":"Семинар"}'
    original_fingerprint = sha256(canonical.encode()).hexdigest()
    assert not equivalent(payload, payload | {"import_fingerprint": None})
    assert equivalent(
        payload,
        payload | {"title": "Новое название", "import_fingerprint": original_fingerprint},
    )
    assert not equivalent(
        payload | {"title": "Новое название"},
        payload | {"import_fingerprint": original_fingerprint},
    )


@pytest.mark.asyncio
async def test_recovered_exact_row_keeps_original_import_counter():
    def upstream(request):
        headers = (
            {"X-Import-Recovered": "1"} if request.headers["Idempotency-Key"] == "job:2" else {}
        )
        return httpx.Response(200, headers=headers)

    row = read_workbook(
        xlsx(
            REGISTRATION_HEADERS,
            ("R-1", "S-1", "E-1", "Зарегистрирован"),
        ),
        "registrations",
        ZONE,
    )[0]
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        api = SourceAPI(client, "http://students", "http://events")
        recovered = await api.import_row("registrations", row, row.values, "job")
        duplicate = await api.import_row("registrations", row, row.values, "other")
    assert recovered.status == "valid"
    assert duplicate.status == "duplicate"
