import os
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from openpyxl import load_workbook

pytestmark = pytest.mark.integration


@pytest.fixture
def client():
    base_url = os.getenv("PRICING_TEST_BASE_URL")
    if not base_url:
        pytest.skip("Set PRICING_TEST_BASE_URL to the API of a dedicated test database")
    with httpx.Client(base_url=base_url, timeout=30) as connection:
        yield connection


def sample(store):
    return {
        "labels": (
            "labels.csv",
            (
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                f"{store},P1,89.99,promo,2026-04-01T08:00:00Z,2026-04-01T08:20:00Z,promo\n"
                f"{store},P1,89.99,promo,2026-04-01T08:00:00Z,2026-04-01T08:20:00Z,promo\n"
                f"{store},P2,bad,regular,2026-04-01T08:00:00Z,,promo\n"
            ).encode(),
        ),
        "cash_prices": (
            "cash_prices.csv",
            (
                "store_id,product_id,cash_price,active_from,source_price_list\n"
                f"{store},P1,99.99,2026-04-01T08:00:00Z,PL-01\n"
                f"{store},P1,89.99,2026-04-01T10:00:00Z,PL-02\n"
            ).encode(),
        ),
        "complaints": (
            "complaints.csv",
            (
                "case_id,store_id,product_id,complaint_time,text\n"
                f"C1,{store},P1,2026-04-01T09:00:00Z,Ценник не совпадает\n"
            ).encode(),
        ),
    }


def test_upload_to_confirmed_check_and_excel(client):
    assert client.get("/health/ready").json() == {"status": "ready"}
    store = "test-" + uuid4().hex
    files = sample(store)
    request = {"files": files, "data": {"as_of": "2026-04-01T09:30:00Z"}}

    created = client.post("/api/v1/batches", **request)
    assert created.status_code == 201, created.text
    batch = created.json()
    path = f"/api/v1/batches/{batch['id']}"
    assert created.headers["location"] == path
    assert batch["counts"]["labels"] == 1
    assert batch["counts"]["import_issues"] == 2

    replay = client.post("/api/v1/batches", **request)
    assert replay.status_code == 200
    assert replay.headers["location"] == path
    assert replay.json()["id"] == batch["id"]

    issues = client.get(path + "/issues", params={"source": "labels"}).json()
    assert [(row["row_number"], row["code"]) for row in issues["items"]] == [
        (3, "duplicate"),
        (4, "invalid_value"),
    ]
    checks = client.get(
        path + "/checks",
        params={"store_id": store, "product_id": "P1", "current": True, "risk": "high"},
    ).json()
    assert checks["total"] == 1
    item = checks["items"][0]
    assert item["cash_minus_label"] == "10.00"
    assert item["ended_at"] is None
    assert "price_difference" in item["reason_codes"]
    assert item["complaint_ids"] == ["C1"]

    check_path = f"/api/v1/checks/{item['id']}"
    details = client.get(check_path).json()
    assert details["inputs"]["labels"][0]["row_number"] == 2
    assert details["inputs"]["cash_prices"][0]["source_price_list"] == "PL-01"
    assert details["inputs"]["complaints"][0]["case_id"] == "C1"
    assert details["history"] == []

    before = client.get(path + "/summary").json()
    assert before["confirmed_share"] is None
    assert before["average_resolution_minutes"] is None
    assert before["price_complaints"] == 1
    assert before["comparable_promo_positions"] == 1
    assert before["promo_discrepancy_share"] == 1
    assert before["stores"][0]["risk"] == "high"

    state_path = check_path + "/status"
    assert client.patch(state_path, json={"status": "resolved"}).status_code == 409
    saved = client.patch(state_path, json={"status": "confirmed", "note": "Сверено в магазине"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["checked_at"]
    assert saved.json()["history"][0]["note"] == "Сверено в магазине"
    assert len(client.patch(state_path, json={"status": "confirmed"}).json()["history"]) == 1
    resolved = client.patch(state_path, json={"status": "resolved"}).json()
    assert [entry["new_status"] for entry in resolved["history"]] == ["confirmed", "resolved"]
    assert resolved["resolved_at"]

    after = client.get(path + "/summary").json()
    assert after["confirmed_share"] == 1
    assert after["resolved_checks"] == 1
    assert after["average_resolution_minutes"] >= 0

    report = client.get(path + "/export.xlsx")
    assert report.status_code == 200, report.text
    assert report.headers["content-type"].endswith(".sheet")
    book = load_workbook(BytesIO(report.content), read_only=True)
    try:
        assert book.sheetnames == ["Проверки", "Магазины", "Общая сводка", "Ошибки импорта"]
        assert book["Проверки"].max_row == before["checks"] + 1
        assert book["Ошибки импорта"].max_row == 3
    finally:
        book.close()


def test_quality_includes_dated_invalid_pair_and_pages_without_losing_total(client):
    store = "quality-" + uuid4().hex
    created = client.post(
        "/api/v1/batches",
        files=sample(store),
        data={"as_of": "2026-04-01T09:30:00Z"},
    )
    assert created.status_code == 201, created.text
    path = f"/api/v1/batches/{created.json()['id']}/quality"
    cell = client.get(path).json()["rows"][0]["cells"][0]
    assert (cell["observed"], cell["comparable"], cell["invalid"]) == (2, 1, 1)
    response = client.get(
        path + "/pairs",
        params={"store_id": store, "day": "2026-04-01", "reason": "invalid", "limit": 1},
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["total"] == cell["invalid"]
    assert detail["items"][0]["product_id"] == "P2"
    assert detail["items"][0]["block_events"] == [
        {
            "reason": "invalid",
            "source": "labels",
            "row_number": 4,
            "occurred_at": "2026-04-01T08:00:00Z",
            "part_id": "",
        }
    ]
    outside = client.get(
        path + "/pairs",
        params={"store_id": store, "day": "2026-04-01", "offset": 2, "limit": 1},
    )
    assert outside.status_code == 200, outside.text
    assert outside.json()["total"] == 2
    assert outside.json()["items"] == []


def test_timeline_priority_map_and_comparison(client):
    store = "map-" + uuid4().hex
    files = sample(store)
    created = client.post(
        "/api/v1/batches", files=files, data={"as_of": "2026-04-01T09:30:00Z"}
    )
    assert created.status_code == 201, created.text
    batch_id = created.json()["id"]
    path = f"/api/v1/batches/{batch_id}"
    checks = client.get(path + "/checks", params={"store_id": store, "product_id": "P1"}).json()
    item = checks["items"][0]

    detail = client.get(f"/api/v1/checks/{item['id']}").json()
    kinds = [event["kind"] for event in detail["timeline"]]
    assert {"cash_price", "label_change", "printed", "complaint"} <= set(kinds)
    assert "print_missing" not in kinds
    assert any("Цена по данным о ценнике" in event["detail"] for event in detail["timeline"])
    assert not any(
        event["kind"] == "cash_price" and "89,99" in event["detail"] for event in detail["timeline"]
    )
    assert item["cash_minus_label"] == "10.00"

    priority = client.get(path + "/priority", params={"store_id": store}).json()
    assert [(row["product_id"], row["risk"]) for row in priority] == [
        ("P1", "high"),
        ("P2", "medium"),
    ]
    assert priority[0]["id"] == item["id"]

    heatmap = client.get(path + "/heatmap").json()
    cell = next(
        cell
        for row in heatmap["rows"]
        if row["store_id"] == store
        for cell in row["cells"]
        if cell["day"] == "2026-04-01"
    )
    assert cell["count"] == 1
    listed = client.get(path + "/checks", params={"store_id": store, "day": "2026-04-01"}).json()
    assert any(row["id"] == item["id"] for row in listed["items"])

    later = client.post("/api/v1/batches", files=files, data={"as_of": "2026-04-01T11:00:00Z"})
    assert later.status_code == 201, later.text
    compared = client.get(
        "/api/v1/compare", params={"previous": batch_id, "current": later.json()["id"]}
    ).json()
    aligned = [
        row
        for row in compared["aligned"]
        if row["store_id"] == store and row["product_id"] == "P1"
    ]
    assert len(aligned) == 1
    assert aligned[0]["previous_check_id"] == item["id"]
    assert aligned[0]["current_label"] == "89.99"
    assert aligned[0]["current_cash"] == "89.99"
    assert client.get(f"/api/v1/checks/{item['id']}").json()["status"] == "open"


def test_rejects_invalid_structure_and_timestamp(client):
    files = sample("test-" + uuid4().hex)
    files["labels"] = ("labels.csv", b"wrong,headers\na,b\n")
    structure = client.post("/api/v1/batches", files=files)
    assert structure.status_code == 422
    assert "headers" in structure.json()["detail"]
    invalid_cutoff = client.post(
        "/api/v1/batches", files=sample("x"), data={"as_of": "2026-04-01T09:30:00"}
    )
    assert invalid_cutoff.status_code == 422


def wait_job(client, job_id, timeout=40):
    import time

    deadline = time.time() + timeout
    body = None
    while time.time() < deadline:
        response = client.get(f"/api/v1/import-jobs/{job_id}")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        if body["status"] in {"succeeded", "failed"}:
            return body
        time.sleep(0.4)
    raise AssertionError(body)


def test_async_import_matches_sync_batch(client):
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    assert "/api/v1/import-jobs" in schema.json()["paths"]
    store = "job-" + uuid4().hex
    files = sample(store)
    data = {"as_of": "2026-04-01T09:30:00Z", "print_delay_minutes": "120"}
    created = client.post("/api/v1/import-jobs", files=files, data=data)
    assert created.status_code == 202, created.text
    assert created.headers["location"].endswith(f"/import-jobs/{created.json()['job_id']}")
    job = wait_job(client, created.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["batch_id"]
    sync = client.post("/api/v1/batches", files=files, data=data)
    assert sync.status_code == 200, sync.text
    assert sync.json()["id"] == job["batch_id"]
    replay = client.post("/api/v1/import-jobs", files=files, data=data)
    assert replay.status_code == 200, replay.text
    assert replay.json()["job_id"] == created.json()["job_id"]
    missing = client.get(f"/api/v1/import-jobs/{uuid4()}")
    assert missing.status_code == 404


def test_async_import_rejects_bad_files_without_a_batch(client):
    files = sample("bad-" + uuid4().hex)
    files["labels"] = ("labels.txt", files["labels"][1])
    rejected = client.post("/api/v1/import-jobs", files=files)
    assert rejected.status_code == 422
    files["labels"] = ("labels.csv", b"wrong,headers\n")
    accepted = client.post("/api/v1/import-jobs", files=files)
    assert accepted.status_code == 202, accepted.text
    failed = wait_job(client, accepted.json()["job_id"])
    assert failed["status"] == "failed"
    assert failed["batch_id"] is None
    assert failed["error"]["code"] == "invalid_input"
    assert "ценник" in failed["error"]["message"]
    huge = sample("huge-" + uuid4().hex)
    huge["labels"] = ("labels.csv", b"x" * (20 * 1024 * 1024 + 1))
    oversized = client.post("/api/v1/import-jobs", files=huge)
    assert oversized.status_code == 413
