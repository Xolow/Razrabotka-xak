"""Generator profiles stay reproducible and the part parser matches the file parser."""

from pathlib import Path

from price_control.inputs import parse_sources, parse_tables
from scripts.profiles import write_case, write_large


def test_case_profile_keeps_the_screenshot_example(tmp_path: Path):
    write_case(tmp_path, seed=7)
    labels = (tmp_path / "labels.csv").read_text(encoding="utf-8")
    complaints = (tmp_path / "complaints.csv").read_text(encoding="utf-8")
    assert "103,45002,119.99,promo,2026-04-01 07:35,2026-04-02 10:00,promo" in labels
    assert "C-003,103,45002,2026-04-01 19:20" in complaints
    assert (tmp_path / "manifest.json").is_file()
    assert (tmp_path / "expectations.json").is_file()
    report = (tmp_path / "report.json").read_text(encoding="utf-8")
    assert '"ok": true' in report


def test_case_fixture_preserves_all_photo_rows(tmp_path: Path):
    import csv
    import json

    write_case(tmp_path)
    def rows(name):
        with (tmp_path / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    labels = rows("labels")
    cash = rows("cash_prices")
    complaints = rows("complaints")
    assert [(r["store_id"], r["product_id"], r["price_label"], r["label_type"], r["source"]) for r in labels] == [
        ("101", "45001", "89.99", "regular", "price_order"),
        ("101", "45002", "129.99", "promo", "promo"),
        ("101", "45003", "59.99", "regular", "price_order"),
        ("102", "45001", "91.99", "regular", "price_order"),
        ("102", "45004", "199.99", "promo", "promo"),
        ("103", "45002", "119.99", "promo", "promo"),
    ]
    assert [(r["store_id"], r["product_id"], r["cash_price"], r["source_price_list"]) for r in cash] == [
        ("101", "45001", "89.99", "PL-1001"), ("101", "45002", "139.99", "PL-1001"),
        ("101", "45003", "59.99", "PL-1001"), ("102", "45001", "91.99", "PL-1002"),
        ("102", "45004", "209.99", "PL-1002"), ("103", "45002", "139.99", "PL-1003"),
    ]
    assert [r["text"] for r in complaints] == [
        "На полке 129.99, на кассе 139.99", "Акционный ценник, но скидки нет",
        "Цена на ценнике ниже, кассир долго разбирался",
    ]
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert (manifest["stores"], manifest["products"], manifest["days"]) == (3, 4, 2)


def test_small_large_profile_is_deterministic(tmp_path: Path):
    from datetime import date

    first, second = tmp_path / "a", tmp_path / "b"
    kwargs = {
        "seed": 3,
        "stores": 2,
        "products": 20,
        "days": 3,
        "start": date(2026, 4, 1),
        "daily_update_percent": 1,
    }
    write_large(first, **kwargs)
    write_large(second, **kwargs)
    left = {
        path.relative_to(first).as_posix(): path.read_bytes()
        for path in first.rglob("*.csv")
    }
    right = {
        path.relative_to(second).as_posix(): path.read_bytes()
        for path in second.rglob("*.csv")
    }
    assert left == right
    report = __import__("json").loads((first / "report.json").read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["stores"] >= 2
    assert report["products_in_price_files"] == 20
    assert any(b"103,45002,119.99" in payload for payload in left.values())


def test_part_parser_matches_the_byte_parser(tmp_path: Path):
    payload = {
        "labels": "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
        "s,p,10.00,regular,2026-04-01T08:00:00+03:00,,desk\n"
        "s,p,10.00,regular,2026-04-01T08:00:00+03:00,,desk\n"
        "s,q,nope,regular,2026-04-01T08:00:00+03:00,,desk\n",
        "cash_prices": "store_id,product_id,cash_price,active_from,source_price_list\n"
        "s,p,12.50,2026-04-01T08:00:00+03:00,PL\n"
        "s,p,13.50,2026-04-01T08:00:00+03:00,PL\n",
        "complaints": "case_id,store_id,product_id,complaint_time,text\n"
        'c1,s,p,2026-04-01T09:00:00+03:00,"строка ""в кавычках""\nи перенос"\n',
    }
    files = {}
    for name, text in payload.items():
        path = tmp_path / f"{name}.csv"
        path.write_bytes(text.encode())
        files[name] = path
    tables = {}
    import csv

    for name, path in files.items():
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            tables[name] = [(reader.line_num, row) for row in reader]
    sources = {name: (path.name, path.read_bytes()) for name, path in files.items()}
    left = parse_sources(sources)
    right = parse_tables(tables)
    assert [(row.store_id, row.product_id, row.price_label) for row in left.labels] == [
        (row.store_id, row.product_id, row.price_label) for row in right.labels
    ]
    assert [(issue.code, issue.row_number) for issue in left.issues] == [
        (issue.code, issue.row_number) for issue in right.issues
    ]
    assert left.complaints[0].text == right.complaints[0].text == 'строка "в кавычках"\nи перенос'
    assert left.blocked_positions == right.blocked_positions


def test_large_rejects_nonempty_output_without_deleting_files(tmp_path: Path):
    from datetime import date

    import pytest

    existing = tmp_path / "labels" / "old.csv"
    existing.parent.mkdir()
    existing.write_text("keep me", encoding="utf-8")
    with pytest.raises(SystemExit, match="не пуст"):
        write_large(tmp_path, seed=42, stores=1, products=1, days=1,
                    start=date(2026, 4, 1), daily_update_percent=1)
    assert existing.read_text(encoding="utf-8") == "keep me"


def test_range_profile_rescans_catalog_across_parts_and_detects_corruption(tmp_path: Path):
    import json
    from datetime import date

    import pytest

    from scripts.large_profile import verify_generated

    write_large(tmp_path, seed=42, stores=3, products=4001, days=2,
                start=date(2026, 4, 1), daily_update_percent=100)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    report = verify_generated(tmp_path, manifest)
    assert manifest["partition_scheme"] == "range-v1"
    assert manifest["part_size"] == 4000
    assert report["parts"] == 2
    assert report["products_in_price_files"] == 4001
    assert report["observed_label_days"] == 2
    assert all(item["rows"] <= 100000 for item in manifest["files"])
    path = tmp_path / manifest["files"][0]["path"]
    with path.open("a", encoding="utf-8") as handle:
        handle.write("corruption\n")
    with pytest.raises(ValueError, match="контрольная сумма"):
        verify_generated(tmp_path, manifest)


def test_range_profile_has_quality_cases_and_connected_incident(tmp_path: Path):
    from datetime import date
    from types import SimpleNamespace
    from uuid import uuid4

    from price_control.analysis import analyze
    from price_control.rules import group_incidents

    write_large(tmp_path, seed=42, stores=3, products=20, days=20,
                start=date(2026, 4, 1), daily_update_percent=1)
    import json
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["store_days_with_labels"] == report["store_days_with_cash"] == 60
    sources = {
        kind: (f"{kind}.csv", (tmp_path / kind / "R00000000.csv").read_bytes())
        for kind in ("labels", "cash_prices", "complaints")
    }
    dataset = parse_sources(sources)
    assert {issue.code for issue in dataset.issues} >= {"duplicate", "invalid_value"}
    assert any(row.printed_at is None for row in dataset.labels)
    result = analyze(dataset, print_delay_minutes=120)
    checks = [SimpleNamespace(
        id=uuid4(), store_id=f.store_id, product_id=f.product_id, risk=f.risk,
        label_price=f.label_price, cash_price=f.cash_price, complaint_ids=list(f.complaint_ids),
        reason_codes=list(f.reason_codes), status="open", ended_at=f.ended_at,
        started_at=f.started_at, recommendation=f.recommendation,
        evidence={"cash_source": f.cash_source, "cash_active_from": f.cash_active_from},
        cash_source=f.cash_source, cash_active_from=f.cash_active_from,
    ) for f in result.findings]
    groups = group_incidents(checks)["groups"]
    assert any(group["stores"] >= 3 for group in groups)
    assert sum(bool(f.complaint_ids) for f in result.findings if f.cash_source == "PL-WAVE") >= 3


def test_range_profile_fills_sparse_observation_days(tmp_path: Path):
    import json
    from datetime import date

    write_large(tmp_path, seed=42, stores=1, products=1, days=20,
                start=date(2026, 4, 1), daily_update_percent=0)
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["products_in_price_files"] == 1
    assert report["observed_label_days"] == 20
    assert report["store_days_with_labels"] == 20
    assert report["malformed_price_rows"] == 3
    assert report["duplicate_rows"] == 1


def test_large_cli_defaults_and_explicit_product_override(monkeypatch, tmp_path):
    import sys

    import scripts.profiles
    from scripts.generate_data import main

    calls = []
    monkeypatch.setattr(scripts.profiles, "write_large", lambda *args, **kwargs: calls.append(kwargs))
    base = ["generate_data.py", "--profile", "large", "--output", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", base)
    main()
    assert (calls[-1]["stores"], calls[-1]["products"], calls[-1]["days"]) == (5, 150, 7)
    monkeypatch.setattr(sys, "argv", [*base, "--products", "17"])
    main()
    assert calls[-1]["products"] == 17
