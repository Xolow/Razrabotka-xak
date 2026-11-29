"""Generate reproducible, entirely fictional price-control spreadsheets."""

from __future__ import annotations

import argparse
import csv
import io
import random
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

HEADERS = {
    "labels": (
        "store_id",
        "product_id",
        "price_label",
        "label_type",
        "changed_at",
        "printed_at",
        "source",
    ),
    "cash_prices": ("store_id", "product_id", "cash_price", "active_from", "source_price_list"),
    "complaints": ("case_id", "store_id", "product_id", "complaint_time", "text"),
}


def generate_rows(seed: int = 42) -> dict[str, list[list[object]]]:
    """Build the reproducible fictional source rows shared by CLI and demo API."""
    rng = random.Random(seed)
    rows = {name: [] for name in HEADERS}
    start = datetime(2026, 1, 5, 8)
    for store in range(1, 4):
        for product in range(1, 61):
            store_id, product_id = f"S{store:03}", f"P{product:04}"
            for day in range(7):
                date = start + timedelta(days=day)
                price = rng.randint(3000, 30000) / 100
                mismatch = (product + day + store) % 5 == 0
                promo = (product + day) % 9 == 0
                difference = 5 if (product + store) % 2 else -5
                label_price = round(price + difference, 2) if mismatch else price
                print_minutes = 200 if (product + day) % 13 == 0 else 20
                if day < 6 and (product + day) % 19 == 0:
                    print_minutes = 1600
                printed = (
                    None if (product + day) % 11 == 0 else date + timedelta(minutes=print_minutes)
                )
                rows["labels"].append(
                    [
                        store_id,
                        product_id,
                        label_price,
                        "promo" if promo else "regular",
                        date,
                        printed,
                        "synthetic",
                    ]
                )
                rows["cash_prices"].append([store_id, product_id, price, date, "synthetic"])
                if mismatch and product % 3 == 0:
                    rows["complaints"].append(
                        [
                            f"C{store:03}-{product:04}-{day}",
                            store_id,
                            product_id,
                            date + timedelta(hours=2),
                            "Вымышленное обращение о расхождении цен",
                        ]
                    )
    rows["labels"].append(rows["labels"][0].copy())
    rows["labels"].append(["S001", "P0001", "bad-price", "regular", start, None, "synthetic"])
    rows["labels"].append(["S001", "P0002", 10, "regular", "invalid-date", None, "synthetic"])
    rows["cash_prices"].append(["S002", "P0003", -1, start, "synthetic"])
    rows["complaints"].append(["bad-case", "", "P0001", start, "Пропуск магазина"])
    _append_demo_scenarios(rows)
    return rows


def _append_demo_scenarios(rows) -> None:
    """Small, fixed stories for the incident rule, the shift plan and data quality.

    Dates stay inside 5–11 January 2026 so the original seven-day demo span holds.
    """
    from zoneinfo import ZoneInfo

    from price_control.rules import window_bounds

    zone = ZoneInfo("Europe/Moscow")
    anchor = datetime(2026, 1, 6, 15, 0, tzinfo=zone)
    start, end = window_bounds(anchor, 60)

    def local(moment: datetime) -> datetime:
        return moment.astimezone(zone).replace(tzinfo=None)

    inside = [local(start + timedelta(minutes=5 + 8 * index)) for index in range(5)]
    outside = local(end)
    stamp = datetime(2026, 1, 6, 9, 0)
    later = datetime(2026, 1, 6, 18, 0)
    for index, store in enumerate(("I01", "I02", "I03", "I04", "I05")):
        label = 100.0
        rows["labels"].append([store, "W01", label, "regular", inside[index], inside[index] + timedelta(minutes=20), "synthetic"])
        rows["cash_prices"].append([store, "W01", 120.0, inside[index], "PL-WAVE"])
    rows["labels"].append(["I01", "W01", 110.0, "regular", inside[0] + timedelta(minutes=10), inside[0] + timedelta(minutes=30), "synthetic"])
    rows["labels"].append(["I06", "W01", 100.0, "regular", inside[0], inside[0] + timedelta(minutes=20), "synthetic"])
    rows["cash_prices"].append(["I06", "W01", 120.0, inside[0], "PL-OTHER"])
    rows["labels"].append(["I07", "W01", 100.0, "regular", inside[1], inside[1] + timedelta(minutes=20), "synthetic"])
    rows["cash_prices"].append(["I07", "W01", 80.0, inside[1], "PL-WAVE"])
    rows["labels"].append(["I08", "W01", 100.0, "regular", outside, outside + timedelta(minutes=20), "synthetic"])
    rows["cash_prices"].append(["I08", "W01", 120.0, outside, "PL-WAVE"])
    rows["complaints"].append(
        [
            "WAVE-1",
            "I01",
            "W01",
            inside[0] + timedelta(hours=1),
            'Покупатель сказал: «цена не та», и добавил "кавычки".\nВторая строка.',
        ]
    )
    for index in range(1, 13):
        product = f"A{index:02d}"
        rows["labels"].append(["PLAN", product, 100.0, "regular", stamp, stamp + timedelta(minutes=20), "synthetic"])
        rows["cash_prices"].append(["PLAN", product, 180.0 - index, stamp, "PL-PLAN"])
    rows["labels"].append(["PLAN", "A01", 105.0, "regular", stamp + timedelta(hours=2), stamp + timedelta(hours=2, minutes=20), "synthetic"])
    rows["complaints"].append(["PLAN-A01", "PLAN", "A01", stamp + timedelta(hours=1), "Нужно проверить ценник"])
    rows["labels"].append(["PLAN", "A14", 100.0, "regular", stamp, stamp + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["PLAN", "A14", 150.0, stamp, "PL-PLAN"])
    rows["labels"].append(["PLAN", "A14", 100.0, "regular", later, later + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["PLAN", "A14", 100.0, later, "PL-PLAN"])
    noon = datetime(2026, 1, 6, 10, 0)
    rows["labels"].append(["Q1", "QA", 10.0, "regular", noon, noon + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q1", "QB", 10.0, noon, "PL-Q"])
    rows["labels"].append(["Q1", "QC", 15.0, "regular", noon, noon + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q1", "QC", 15.0, noon, "PL-Q"])
    rows["cash_prices"].append(["Q1", "QC", 16.0, noon, "PL-Q"])
    rows["labels"].append(["Q1", "QD", 20.0, "regular", noon, noon + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q1", "QD", 20.0, noon, "PL-Q"])
    rows["labels"].append(["Q2", "R1", 30.0, "regular", noon, noon + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q2", "R1", 30.0, noon, "PL-Q"])
    rows["labels"].append(["Q2", "R2", 40.0, "regular", noon, noon + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q2", "R2", 40.0, noon, "PL-Q"])
    eighth = datetime(2026, 1, 8, 10, 0)
    rows["labels"].append(["Q3", "Z1", 50.0, "regular", eighth, eighth + timedelta(minutes=15), "synthetic"])
    rows["cash_prices"].append(["Q3", "Z1", 50.0, eighth, "PL-Q"])


def generate_sources(seed: int = 42) -> dict[str, tuple[str, bytes]]:
    """Return stable UTF-8 CSV source files suitable for internal ingestion."""
    rows = generate_rows(seed)
    sources = {}
    for name, header in HEADERS.items():
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(header)
        for row in rows[name]:
            writer.writerow(
                value.isoformat() if isinstance(value, datetime) else value for value in row
            )
        sources[name] = (f"{name}.csv", output.getvalue().encode("utf-8"))
    return sources


def generate(output: Path, seed: int = 42) -> None:
    rows = generate_rows(seed)
    output.mkdir(parents=True, exist_ok=True)
    for name, header in HEADERS.items():
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = name
        sheet.append(header)
        for row in rows[name]:
            sheet.append(row)
        workbook.save(output / f"{name}.xlsx")
        workbook.close()


def main() -> None:
    import sys

    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--profile", choices=("case", "demo", "large"), default="demo")
    parser.add_argument("--stores", type=int)
    parser.add_argument("--products", type=int)
    parser.add_argument("--days", type=int)
    parser.add_argument("--start", help="Дата начала ГГГГ-ММ-ДД, для large по умолчанию 2026-04-01")
    parser.add_argument("--daily-update-percent", type=float, default=1.0)
    args = parser.parse_args()
    if args.profile == "demo":
        from scripts.profiles import write_demo

        write_demo(args.output, args.seed)
    elif args.profile == "case":
        from scripts.profiles import write_case

        write_case(args.output, args.seed)
    else:
        from datetime import date

        from scripts.profiles import write_large

        start = date.fromisoformat(args.start) if args.start else date(2026, 4, 1)
        write_large(
            args.output,
            seed=args.seed,
            stores=args.stores or 50,
            products=args.products or 1_000_000,
            days=args.days or 30,
            start=start,
            daily_update_percent=args.daily_update_percent,
        )


if __name__ == "__main__":
    main()
