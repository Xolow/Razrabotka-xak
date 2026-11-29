"""Generator profiles stay reproducible and the part parser matches the file parser."""

from pathlib import Path

from price_control.inputs import parse_sources, parse_tables
from scripts.profiles import write_case, write_large


def test_case_profile_keeps_the_screenshot_example(tmp_path: Path):
    write_case(tmp_path, seed=7)
    labels = (tmp_path / "labels.csv").read_text(encoding="utf-8")
    complaints = (tmp_path / "complaints.csv").read_text(encoding="utf-8")
    assert "103,45002,119.99,regular,01.04.2026 07:35,02.04.2026 10:00,журнал цен" in labels
    assert "C-003,103,45002,01.04.2026 19:20" in complaints
    assert (tmp_path / "manifest.json").is_file()
    assert (tmp_path / "expectations.json").is_file()
    report = (tmp_path / "report.json").read_text(encoding="utf-8")
    assert '"ok": true' in report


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
    assert report["products_in_price_files"] >= 20
    assert "103,45002,119.99" in (first / "labels").joinpath("103-b00.csv").read_text(encoding="utf-8") or any(
        b"103,45002,119.99" in payload for payload in left.values()
    )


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
