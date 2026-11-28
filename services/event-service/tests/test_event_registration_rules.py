from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from club.web import ApiError
from event_service.events import (
    ensure_attendance_open,
    ensure_event_started,
    event_record,
    import_fingerprint,
)
from event_service.models import Event, Status
from event_service.registrations import check_transition, create_registration, ensure_student
from event_service.schemas import (
    EventCreate,
    EventImport,
    RegistrationCreate,
    RegistrationImport,
    UndoAttendance,
)
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession


def test_event_requires_positive_integer_capacity_and_timezone():
    data = {
        "title": "Тестовое мероприятие",
        "location": "Аудитория",
        "organizer": "Команда клуба",
        "event_datetime": "2026-10-05T18:00:00+03:00",
    }
    for invalid in (0, -1, 1.5, "2", False, 2_147_483_648):
        with pytest.raises(ValidationError):
            EventCreate(**data, capacity=invalid)
    with pytest.raises(ValidationError):
        EventCreate(**{**data, "event_datetime": "2026-10-05T18:00:00"}, capacity=2)
    assert EventCreate(**data, capacity=2).event_datetime == datetime(2026, 10, 5, 15, tzinfo=UTC)


def test_event_import_fingerprint_matches_equivalent_timezone_offsets():
    data = {
        "external_id": "TEST-EVENT",
        "title": "Тестовое мероприятие",
        "location": "Аудитория",
        "organizer": "Команда клуба",
        "capacity": 2,
    }
    moscow = EventImport(**data, event_datetime="2026-10-05T18:00:00+03:00")
    utc = EventImport(**data, event_datetime="2026-10-05T15:00:00Z")
    assert import_fingerprint(moscow) == import_fingerprint(utc)


def test_event_record_exposes_remaining_seats():
    now = datetime.now(UTC)
    event = Event(
        id=uuid4(),
        external_id=None,
        title="Тестовое мероприятие",
        event_datetime=now,
        location="Аудитория",
        organizer="Команда клуба",
        capacity=3,
        created_at=now,
        updated_at=now,
    )
    row = event_record(event, 2)
    assert row.occupied_places == 2
    assert row.available_places == 1
    assert row.attendance_closed_at is None


def test_attendance_can_begin_at_the_scheduled_start():
    start = datetime.now(UTC)
    event = Event(event_datetime=start)
    with pytest.raises(ApiError) as exc:
        ensure_event_started(event, start - timedelta(microseconds=1))
    assert exc.value.code == "EVENT_NOT_STARTED"
    ensure_event_started(event, start)


def test_closed_attendance_blocks_mutations():
    event = Event(attendance_closed_at=datetime.now(UTC))
    with pytest.raises(ApiError) as exc:
        ensure_attendance_open(event)
    assert exc.value.code == "ATTENDANCE_CLOSED"
    event.attendance_closed_at = None
    ensure_attendance_open(event)


@pytest.mark.parametrize("status", list(Status))
def test_import_accepts_missing_business_dates(status):
    row = RegistrationImport(
        external_id="TEST-REG", event_id=uuid4(), student_id=uuid4(), status=status
    )
    assert row.registered_at is None
    assert row.cancelled_at is None
    assert row.attended_at is None


def test_import_rejects_cancellation_date_for_active_registration():
    with pytest.raises(ValidationError):
        RegistrationImport(
            external_id="TEST-REG",
            event_id=uuid4(),
            student_id=uuid4(),
            status=Status.REGISTERED,
            cancelled_at=datetime.now(UTC),
        )


@pytest.mark.parametrize("current", list(Status))
@pytest.mark.parametrize("target", list(Status))
def test_status_transitions_are_explicit_and_repeated_actions_are_noops(current, target):
    if current == target:
        assert check_transition(current, target) is False
    elif current == Status.REGISTERED or (current, target) == (Status.ATTENDED, Status.REGISTERED):
        assert check_transition(current, target) is True
    else:
        with pytest.raises(ApiError) as exc:
            check_transition(current, target)
        assert exc.value.status == 409
        assert exc.value.code == "INVALID_STATUS_TRANSITION"


@pytest.mark.parametrize("reason", [None, "", " \t\n "])
def test_undo_attendance_requires_a_nonempty_reason(reason):
    with pytest.raises(ValidationError):
        UndoAttendance(reason=reason)
    assert UndoAttendance(reason=" Исправление отметки ").reason == "Исправление отметки"


@pytest.mark.parametrize(
    ("status_code", "payload", "expected"),
    [
        (404, {}, "STUDENT_NOT_FOUND"),
        (503, {}, "SERVICE_UNAVAILABLE"),
        (200, {}, "SERVICE_UNAVAILABLE"),
        (200, {"archived": True}, "STUDENT_ARCHIVED"),
        (200, {"archived": False}, None),
    ],
)
async def test_student_lookup_handles_missing_archived_and_unavailable_students(
    status_code, payload, expected
):
    student_id = uuid4()

    def respond(request):
        assert request.url.path == f"/internal/students/{student_id}"
        assert request.headers["X-Internal-Token"] == "test"
        return httpx.Response(status_code, json={"id": str(student_id), **payload})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        if expected:
            with pytest.raises(ApiError) as exc:
                await ensure_student(
                    client, "http://student", "test", student_id, allow_archived=False
                )
            assert exc.value.code == expected
        else:
            await ensure_student(client, "http://student", "test", student_id, allow_archived=False)


async def test_registration_cannot_write_when_student_service_is_unavailable():
    def fail(request):
        raise httpx.ConnectError("Student Service unavailable", request=request)

    session = MagicMock(spec=AsyncSession)
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        with pytest.raises(ApiError) as exc:
            await create_registration(
                session,
                RegistrationCreate(event_id=uuid4(), student_id=uuid4()),
                client=client,
                student_url="http://student",
                internal_token="test",
                actor="test",
            )
    assert exc.value.status == 503
    assert exc.value.code == "SERVICE_UNAVAILABLE"
    session.begin.assert_not_called()
    session.add.assert_not_called()
