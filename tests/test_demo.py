import csv
import io

from scripts.generate_data import HEADERS, generate_rows, generate_sources


def test_generated_csv_sources_are_deterministic_and_cover_import_quality_cases():
    first = generate_sources(seed=42)
    second = generate_sources(seed=42)

    assert first == second
    assert set(first) == set(HEADERS)
    parsed = {
        name: list(csv.DictReader(io.StringIO(content.decode("utf-8"))))
        for name, (_, content) in first.items()
    }
    generated = generate_rows(seed=42)

    assert len(parsed["labels"]) >= 5253
    assert len(parsed["cash_prices"]) >= 5251
    assert len(parsed["complaints"]) == len(generated["complaints"])
    assert all(filename == f"{name}.csv" for name, (filename, _) in first.items())
    assert parsed["labels"][0] == parsed["labels"][5250]
    assert any(row["price_label"] == "bad-price" for row in parsed["labels"])
    assert any(row["changed_at"] == "invalid-date" for row in parsed["labels"])
    assert any(row["cash_price"] == "-1" for row in parsed["cash_prices"])
    assert any(row["case_id"] == "bad-case" and not row["store_id"] for row in parsed["complaints"])


def test_demo_exact_catalog_and_daily_store_coverage():
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from price_control.inputs import parse_sources

    dataset = parse_sources(generate_sources(42))
    expected_stores = {f"S{i:03}" for i in range(1, 6)}
    expected_products = {f"P{i:04}" for i in range(1, 151)}
    assert {row.store_id for row in dataset.labels} == expected_stores
    assert {row.product_id for row in dataset.labels} == expected_products
    assert {row.store_id for row in dataset.cash_prices} == expected_stores
    assert {row.product_id for row in dataset.cash_prices} == expected_products
    zone = ZoneInfo("Europe/Moscow")
    days = {row.changed_at.astimezone(zone).date() for row in dataset.labels}
    assert len(days) == 7 and max(days) - min(days) == timedelta(days=6)
    assert {(r.store_id, r.changed_at.astimezone(zone).date()) for r in dataset.labels} == {
        (store, day) for store in expected_stores for day in days
    }
    assert {(r.store_id, r.active_from.astimezone(zone).date()) for r in dataset.cash_prices} == {
        (store, day) for store in expected_stores for day in days
    }
