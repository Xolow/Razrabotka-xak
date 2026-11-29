from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook

from price_control.inputs import HEADERS, InputError, parse_sources
from scripts.generate_data import generate


def sources(labels=None, cash=None, complaints=None):
    return {
        "labels": (
            "labels.csv",
            (
                labels
                or "store_id;product_id;price_label;label_type;changed_at;printed_at;source\n001;002;12,50;regular;2026-01-01 12:00;;test\n"
            ).encode("utf-8-sig"),
        ),
        "cash_prices": (
            "cash.csv",
            (
                cash
                or "store_id,product_id,cash_price,active_from,source_price_list\n001,002,12.50,2026-01-01 12:00,test\n"
            ).encode(),
        ),
        "complaints": (
            "complaints.csv",
            (
                complaints
                or "case_id,store_id,product_id,complaint_time,text\nc1,001,002,2026-01-01 12:00,hello\n"
            ).encode(),
        ),
    }


def test_csv_decimal_timezone_and_optional_print():
    data = parse_sources(sources())
    row = data.labels[0]
    assert (row.store_id, row.product_id, row.price_label, row.printed_at, row.row_number) == (
        "001",
        "002",
        Decimal("12.50"),
        None,
        2,
    )
    assert row.changed_at == datetime(2026, 1, 1, 9, tzinfo=UTC)
    assert not data.issues


def test_bad_rows_conflicts_and_duplicates_block_pairs():
    label = (
        "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
        "s,p,10,regular,2026-01-01,,a\n"
        "s,p,10,regular,2026-01-01,,a\n"
        "s,p,11,regular,2026-01-01,,a\n"
        "s,q,no,regular,2026-01-01,,a\n"
    )
    result = parse_sources(sources(labels=label))
    assert len(result.labels) == 1
    assert {issue.code for issue in result.issues} == {"duplicate", "conflict", "invalid_value"}
    assert result.blocked_positions == {("s", "p"), ("s", "q")}


def test_invalid_identifiers_never_create_pairs_in_csv_or_xlsx():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(HEADERS["cash_prices"])
    sheet.append((101, 45001, 12, "2026-01-01", "PL-1"))
    sheet.append((101.5, 45001, 12, "2026-01-01", "PL-1"))
    sheet.append((101, "UNKNOWN", 12, "2026-01-01", "PL-1"))
    sheet.append(("STORE-1", "P_1", 12, "2026-01-01", "PL-1"))
    binary = BytesIO()
    workbook.save(binary)
    data = sources(
        labels=(
            "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
            "-1,45001,10,regular,2026-01-01,,test\n"
            "000,45001,10,regular,2026-01-01,,test\n"
            "101,45001,10,regular,2026-01-01,,test\n"
        ),
        complaints=(
            "case_id,store_id,product_id,complaint_time,text\n"
            "C-1,101.5,45001,2026-01-01,bad store\n"
            "NULL,101,45001,2026-01-01,bad complaint\n"
            "C-1,101,45001,2026-01-01,valid complaint\n"
        ),
    )
    data["cash_prices"] = ("cash.xlsx", binary.getvalue())
    result = parse_sources(data)
    assert [(row.store_id, row.product_id) for row in result.labels] == [("101", "45001")]
    assert {(row.store_id, row.product_id) for row in result.cash_prices} == {
        ("101", "45001"),
        ("STORE-1", "P_1"),
    }
    assert [row.case_id for row in result.complaints] == ["C-1"]
    assert not result.blocked_positions
    assert len(result.issues) == 6
    assert {issue.code for issue in result.issues} == {"invalid_identifier"}


def test_structure_errors():
    with pytest.raises(InputError):
        parse_sources({"labels": ("x.csv", b"")})
    with pytest.raises(InputError):
        parse_sources(sources(labels="bad,headers\na,b\n"))
    with pytest.raises(InputError):
        parse_sources(sources(), timezone="No/Such_Zone")


def test_conflicting_cases_and_out_of_range_prices_are_reported():
    data = parse_sources(
        sources(
            labels=(
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                "S,P,10000000000000000,regular,2026-01-01,,test\n"
            ),
            complaints=(
                "case_id,store_id,product_id,complaint_time,text\n"
                "C1,S,P,2026-01-01,first\n"
                "C1,S,P,2026-01-01,conflict\n"
            ),
        )
    )
    assert not data.labels and not data.complaints
    assert data.blocked_positions == {("S", "P")}
    assert {(issue.source, issue.code) for issue in data.issues} == {
        ("labels", "invalid_value"),
        ("complaints", "conflict"),
    }


def test_generated_workbooks_are_reproducible_and_covered(tmp_path: Path):
    first, second = tmp_path / "first", tmp_path / "second"
    generate(first, 10)
    generate(second, 10)

    def read(folder):
        return {
            name: (f"{name}.xlsx", (folder / f"{name}.xlsx").read_bytes())
            for name in ("labels", "cash_prices", "complaints")
        }

    left, right = parse_sources(read(first)), parse_sources(read(second))
    assert left == right
    assert len({r.store_id for r in left.labels}) >= 3
    assert len({r.product_id for r in left.labels}) >= 50
    assert len({r.changed_at.date() for r in left.labels}) == 7
    assert any(r.label_type == "promo" for r in left.labels)
    assert any(r.printed_at is None for r in left.labels)
    assert left.complaints and left.issues and left.blocked_positions
