import csv
import os
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from import_sources import FILES, run
from openpyxl import Workbook

FIXTURE = Path(__file__).resolve().parent.parent / "data" / "demo"
BASE_URL = "http://gateway"
WORKSHEET_FIELDS = {
    "students": ("external_id", "full_name", "group_name", "contact"),
    "events": ("external_id", "title", "event_datetime", "location", "capacity", "organizer"),
    "registrations": (
        "external_id",
        "student_external_id",
        "event_external_id",
        "status",
        "registered_at",
        "cancelled_at",
        "attended_at",
    ),
}


def load_fixture(directory: Path) -> dict:
    fixture = {}
    for kind, fields in WORKSHEET_FIELDS.items():
        with (directory / f"{kind}.csv").open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            if tuple(reader.fieldnames or ()) != fields:
                raise ValueError(f"Некорректные столбцы демо-файла {kind}.csv.")
            rows = [{key: val or None for key, val in row.items()} for row in reader]
        fixture[kind] = {row["external_id"]: row for row in rows}
        if len(fixture[kind]) != len(rows) or None in fixture[kind]:
            raise ValueError(f"Некорректные идентификаторы в демо-файле {kind}.csv.")
    for row in fixture["events"].values():
        row["capacity"] = int(row["capacity"])
    return fixture


def write_workbooks(fixture: dict, directory: Path) -> None:
    for kind, fields in WORKSHEET_FIELDS.items():
        book = Workbook()
        book.active.title = f"club_{kind}"
        book.active.append(fields)
        for row in fixture[kind].values():
            book.active.append([row[field] for field in fields])
        book.save(directory / f"{FILES[kind]}.xlsx")
        book.close()


def read_rows(client: httpx.Client, kind: str) -> list[dict]:
    params = {"limit": 200}
    if kind == "students":
        params["include_archived"] = "true"
    page = client.get(f"/api/v1/{kind}", params=params).raise_for_status().json()
    if page["total"] != len(page["items"]):
        raise RuntimeError("Обнаружены посторонние записи в базе демо.")
    return page["items"]


def normalized(row: dict) -> dict:
    return {
        key: datetime.fromisoformat(value)
        if key.endswith(("_at", "_datetime")) and value
        else value
        for key, value in row.items()
    }


def check_fixture(client: httpx.Client, fixture: dict) -> bool:
    complete = True
    fixture_ids = {}
    for kind, expected_rows in fixture.items():
        actual_rows = read_rows(client, kind)
        complete = complete and len(actual_rows) == len(expected_rows)
        if kind != "registrations":
            fixture_ids[kind] = {row["id"]: row["external_id"] for row in actual_rows}
        for row in actual_rows:
            expected = expected_rows.get(row["external_id"])
            if expected is None:
                raise RuntimeError(f"Обнаружены посторонние записи в базе демо ({kind}).")
            actual = dict(row)
            if kind == "students":
                expected = {**expected, "archived": False}
            elif kind == "events":
                expected = {**expected, "attendance_closed_at": None}
            else:
                actual["student_external_id"] = fixture_ids["students"].get(row["student_id"])
                actual["event_external_id"] = fixture_ids["events"].get(row["event_id"])
            if normalized({key: actual[key] for key in expected}) != normalized(expected):
                raise RuntimeError(f"Обнаружены изменённые записи в базе демо ({kind}).")
    return complete


def main() -> None:
    try:
        fixture = load_fixture(FIXTURE)
        with httpx.Client(base_url=BASE_URL, timeout=30) as client:
            response = client.post(
                "/api/v1/auth/login",
                json={
                    "username": os.getenv("DEMO_USERNAME", "organizer"),
                    "password": os.environ["DEMO_PASSWORD"],
                },
            ).raise_for_status()
            client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
            if not check_fixture(client, fixture):
                with TemporaryDirectory(prefix="studentclub-demo-") as temporary:
                    directory = Path(temporary)
                    write_workbooks(fixture, directory)
                    run(directory, BASE_URL, timeout=180)
                if not check_fixture(client, fixture):
                    raise RuntimeError("После импорта в базе демо отсутствуют записи набора.")
        print(
            "Набор демо готов. " + ", ".join(f"{FILES[k]} — {len(v)}" for k, v in fixture.items())
        )
    except (OSError, KeyError, ValueError, httpx.HTTPError, RuntimeError) as error:
        print(f"Демо-набор: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
