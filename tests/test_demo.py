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

    assert {name: len(rows) for name, rows in parsed.items()} == {
        "labels": 1263,
        "cash_prices": 1261,
        "complaints": len(generated["complaints"]),
    }
    assert all(filename == f"{name}.csv" for name, (filename, _) in first.items())
    assert parsed["labels"][0] == parsed["labels"][1260]
    assert any(row["price_label"] == "bad-price" for row in parsed["labels"])
    assert any(row["changed_at"] == "invalid-date" for row in parsed["labels"])
    assert any(row["cash_price"] == "-1" for row in parsed["cash_prices"])
    assert any(row["case_id"] == "bad-case" and not row["store_id"] for row in parsed["complaints"])
