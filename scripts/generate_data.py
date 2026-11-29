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
    for store in range(1, 6):
        for product in range(1, 151):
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
    """Add current incident and shift-plan stories using the shared demo catalog."""
    from zoneinfo import ZoneInfo

    from price_control.rules import window_bounds

    zone = ZoneInfo("Europe/Moscow")
    anchor = datetime(2026, 1, 11, 15, 0, tzinfo=zone)
    start, _end = window_bounds(anchor, 60)
    for index in range(5):
        store = f"S{index + 1:03}"
        stamp = (start + timedelta(minutes=5 + 8 * index)).astimezone(zone).replace(tzinfo=None)
        rows["labels"].append([store, "P0150", 100.0, "regular", stamp, stamp + timedelta(minutes=20), "synthetic"])
        rows["cash_prices"].append([store, "P0150", 120.0, stamp, "PL-WAVE"])
        if index == 0:
            rows["complaints"].append(["WAVE-1", store, "P0150", stamp + timedelta(hours=1),
                                       'Покупатель сказал: «цена не та», и добавил "кавычки".\nВторая строка.'])
    stamp = datetime(2026, 1, 11, 9, 0)
    for index in range(11, 23):
        product = f"P{index:04}"
        rows["labels"].append(["S001", product, 100.0, "regular", stamp, stamp + timedelta(minutes=20), "synthetic"])
        rows["cash_prices"].append(["S001", product, 180.0 - index, stamp, "PL-PLAN"])
    rows["complaints"].append(["PLAN-P0011", "S001", "P0011", stamp + timedelta(hours=1), "Нужно проверить ценник"])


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
    parser.add_argument("--stores", type=int, default=5, help="Магазины для large, по умолчанию 5")
    parser.add_argument(
        "--products", type=int, default=150, help="Уникальные товары для large, по умолчанию 150"
    )
    parser.add_argument("--days", type=int, default=7, help="Дни для large, по умолчанию 7")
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
            stores=args.stores,
            products=args.products,
            days=args.days,
            start=start,
            daily_update_percent=args.daily_update_percent,
        )


if __name__ == "__main__":
    main()
