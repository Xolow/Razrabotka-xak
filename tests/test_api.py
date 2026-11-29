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
