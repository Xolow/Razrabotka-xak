import runpy
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from import_service.workbook import read_workbook

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def seed(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return runpy.run_path(str(ROOT / "scripts" / "seed_demo.py"))


def test_demo_fixture_can_be_loaded_with_production_workbook_parser(seed, tmp_path):
    fixture = seed["load_fixture"](ROOT / "data" / "demo")
    seed["write_workbooks"](fixture, tmp_path)
    for kind, name in seed["FILES"].items():
        rows = read_workbook(tmp_path / f"{name}.xlsx", kind, ZoneInfo("Europe/Moscow"))
        assert len(rows) == len(fixture[kind])
        assert all(row.issue is None for row in rows)

    registrations = fixture["registrations"].values()
    assert [len(rows) for rows in fixture.values()] == [31, 6, 38]
    assert all(row["contact"].endswith(".invalid") for row in fixture["students"].values())
    assert sorted(Counter(row["group_name"] for row in fixture["students"].values()).values()) == [
        1,
        4,
        4,
        5,
        5,
        6,
        6,
    ]
    assert Counter(row["status"] for row in registrations) == {
        "REGISTERED": 16,
        "ATTENDED": 14,
        "CANCELLED": 8,
    }
    assert all(row["student_external_id"] in fixture["students"] for row in registrations)
    assert all(row["event_external_id"] in fixture["events"] for row in registrations)
    occupancy = Counter(
        row["event_external_id"] for row in registrations if row["status"] != "CANCELLED"
    )
    assert [(occupancy[key], row["capacity"]) for key, row in fixture["events"].items()] == [
        (7, 60),
        (5, 16),
        (5, 15),
        (6, 30),
        (5, 40),
        (2, 2),
    ]


def test_preflight_accepts_partial_demo_and_rejects_edits(seed):
    fixture = seed["load_fixture"](ROOT / "data" / "demo")
    saved_students = [
        {**row, "id": str(index), "archived": False}
        for index, row in enumerate(fixture["students"].values())
    ]

    def response(request):
        rows = saved_students if request.url.path.endswith("/students") else []
        return httpx.Response(200, json={"total": len(rows), "items": rows})

    with httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(response)) as client:
        assert not seed["check_fixture"](client, fixture)
        saved_students[0]["archived"] = True
        with pytest.raises(RuntimeError, match="изменённые"):
            seed["check_fixture"](client, fixture)
        saved_students[0]["external_id"] = "unexpected"
        with pytest.raises(RuntimeError, match="посторонние"):
            seed["check_fixture"](client, fixture)
