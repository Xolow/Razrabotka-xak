from datetime import UTC, datetime, timedelta
from uuid import uuid4

from event_service.historical import historical_snapshot


def test_historical_import_distinguishes_undated_and_dated_records():
    observed = datetime(2026, 11, 28, 12, tzinfo=UTC)
    cutoff = observed - timedelta(hours=1)
    started_at = observed - timedelta(days=2)
    event_id = uuid4()
    event = {
        "id": str(event_id),
        "title": "Учёт посещаемости",
        "external_id": None,
        "event_datetime": started_at.isoformat(),
        "location": "Аудитория",
        "organizer": "Тест",
        "capacity": 4,
        "updated_at": started_at.isoformat(),
    }

    def imported(external_id, attendee_at, registered_at):
        return {
            "id": str(uuid4()),
            "external_id": external_id,
            "student_id": str(uuid4()),
            "event_id": str(event_id),
            "status": "ATTENDED",
            "created_at": observed.isoformat(),
            "updated_at": observed.isoformat(),
            "registered_at": registered_at,
            "attended_at": attendee_at,
            "cancelled_at": None,
        }

    undated = imported("R-1", None, None)
    dated = imported("R-2", observed.isoformat(), started_at.isoformat())
    attended_early = imported("R-3", started_at.isoformat(), started_at.isoformat())
    future = imported("R-4", None, (observed + timedelta(hours=1)).isoformat())
    rows = [
        ("event.created", event),
        *(("registration.created", row) for row in (undated, dated, attended_early, future)),
    ]
    result = historical_snapshot(rows, cutoff)[0]
    assert result.unknown_registrations == 1
    assert {row.external_id: row.status for row in result.registrations} == {
        "R-2": "REGISTERED",
        "R-3": "ATTENDED",
    }
    result = historical_snapshot(rows, observed)[0]
    assert result.unknown_registrations == 0
    assert len(result.registrations) == 3
