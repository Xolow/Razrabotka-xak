from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from analytics_service.reports import event_statistics, report_date, workbook
from analytics_service.schemas import EventState
from club.web import ApiError
from openpyxl import load_workbook


def event(title="Учебное мероприятие"):
    return EventState(
        id=uuid4(),
        external_id=None,
        title=title,
        event_datetime=datetime(2030, 8, 1, 14, tzinfo=UTC),
        location="Тестовая аудитория",
        organizer="Тест",
        capacity=4,
        updated_at=datetime(2030, 1, 1, tzinfo=UTC),
    )


def test_attendance_only_after_event_date():
    item = event()
    future = event_statistics(item, 1, 2, 1, report_date("2030-07-31", "Europe/Moscow"))
    past = event_statistics(item, 1, 2, 1, report_date("2030-08-02", "Europe/Moscow"))
    assert (future.occupied_places, future.available_places, future.occupancy_rate) == (3, 1, 75)
    assert future.attendance_rate is None and future.unconfirmed_attendance is None
    assert (past.attendance_rate, past.unconfirmed_attendance, past.cancelled) == (66.67, 1, 1)
    assert (
        event_statistics(item, 0, 0, 0, report_date("2030-08-02", "Europe/Moscow")).attendance_rate
        is None
    )


def test_report_date_end_of_day_and_validation():
    as_of = report_date("2030-08-01", "Europe/Moscow").astimezone(UTC)
    assert as_of == datetime(2030, 8, 1, 20, 59, 59, 999999, tzinfo=UTC)
    with pytest.raises(ApiError):
        report_date("tomorrow", "Europe/Moscow")


def test_export_writes_user_text_as_text():
    item = event("=2+3")
    report = event_statistics(item, 1, 2, 1, report_date("2030-08-02", "Europe/Moscow"))
    data = workbook([report], "Europe/Moscow")
    sheet = load_workbook(BytesIO(data)).active
    assert sheet["B2"].value == "=2+3" and sheet["B2"].data_type == "s"
    assert sheet["C2"].value == datetime(2030, 8, 1, 17)
    assert sheet["F2"].value == 2
