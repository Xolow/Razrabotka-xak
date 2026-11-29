"""Bounded, deterministic range-partitioned synthetic price data."""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.generate_data import HEADERS

ZONE = ZoneInfo("Europe/Moscow")


def verify_generated(output: Path, manifest: dict) -> dict:
    """Rescan files one part at a time; never retain the catalog in memory."""
    groups = {}
    for item in manifest["files"]:
        groups.setdefault(item["part_id"], {})[item["kind"]] = item
    size, products = manifest["part_size"], manifest["products"]
    totals = {kind: 0 for kind in HEADERS}
    observed_stores, observed_days = set(), set()
    store_days = set()
    cash_store_days = set()
    malformed = 0
    duplicates = 0
    missing_print = 0
    expected_parts = (products + size - 1) // size
    if len(groups) != expected_parts:
        raise ValueError("Неверное число частей")
    for number in range(expected_parts):
        part = f"R{number:08d}"
        items = groups.get(part, {})
        seen = {}
        for kind, item in items.items():
            path = output / item["path"]
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != item["sha256"] or path.stat().st_size != item["bytes"]:
                raise ValueError(f"Неверная контрольная сумма {path}")
            indexes = set()
            with path.open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                if reader.fieldnames != list(HEADERS[kind]):
                    raise ValueError(f"Неверный заголовок {path}")
                count = 0
                unique_rows = set()
                for row in reader:
                    count += 1
                    signature = tuple(row.values())
                    if signature in unique_rows:
                        duplicates += 1
                    unique_rows.add(signature)
                    product = row["product_id"]
                    index = 0 if product == "45002" else int(product.removeprefix("P"))
                    expected_product = "45002" if index == 0 else f"P{index:09d}"
                    expected_store = "103" if index % manifest["stores"] == 0 else f"S{index % manifest['stores'] + 1:03d}"
                    wave_store = index == 0 and row["store_id"] in {"103", "S002", "S003"} and manifest["stores"] >= 3
                    if (product != expected_product or (row["store_id"] != expected_store and not wave_store)
                            or not number * size <= index < min((number + 1) * size, products)):
                        raise ValueError(f"Товар или магазин вне диапазона {path}")
                    if kind != "complaints":
                        observed_stores.add(row["store_id"])
                        if kind == "labels" and not row["printed_at"]:
                            missing_print += 1
                        try:
                            timestamp = row["changed_at"] if kind == "labels" else row["active_from"]
                            parsed = datetime.fromisoformat(timestamp)
                            price = row["price_label"] if kind == "labels" else row["cash_price"]
                            from decimal import Decimal, InvalidOperation
                            amount = Decimal(price)
                            if not amount.is_finite() or amount < 0 or not all(row[key] for key in ("source",) if kind == "labels"):
                                raise ValueError("invalid price or required field")
                        except (ValueError, InvalidOperation):
                            malformed += 1
                        else:
                            indexes.add(index)
                            if kind == "labels":
                                observed_days.add(parsed.date().isoformat())
                                store_days.add((row["store_id"], parsed.date().isoformat()))
                            else:
                                cash_store_days.add((row["store_id"], parsed.date().isoformat()))
                if count != item["rows"] or count > 100000:
                    raise ValueError(f"Неверное число строк {path}")
                totals[kind] += count
            seen[kind] = indexes
        expected = set(range(number * size, min((number + 1) * size, products)))
        if seen.get("labels") != expected or seen.get("cash_prices") != expected:
            raise ValueError(f"Неполный каталог части {part}")
    if len(observed_stores) != manifest["stores"]:
        raise ValueError("Неверное число магазинов")
    first_day = date.fromisoformat(manifest["start"])
    expected_days = {(first_day + timedelta(days=offset)).isoformat() for offset in range(manifest["days"])}
    if observed_days != expected_days:
        raise ValueError("Неверное покрытие дней ценовыми наблюдениями")
    if any((store, day) not in store_days or (store, day) not in cash_store_days
           for store in observed_stores for day in expected_days):
        raise ValueError("Не все магазины имеют ценовые наблюдения в каждый день")
    return {"ok": True, "basis": "independent per-part rescan", "rows": totals,
            "stores": len(observed_stores), "products_in_price_files": products,
            "observed_label_days": len(observed_days), "store_days_with_labels": len(store_days), "store_days_with_cash": len(cash_store_days),
            "malformed_price_rows": malformed,
            "duplicate_rows": duplicates, "labels_without_print_time": missing_print,
            "first_label_day": min(observed_days),
            "last_label_day": max(observed_days), "parts": expected_parts}


def write_large(output: Path, *, seed: int, stores: int, products: int, days: int,
                start: date, daily_update_percent: float) -> None:
    if min(stores, products, days) < 1 or products < stores:
        raise SystemExit("Число дней и магазинов должно быть положительным, товаров не меньше магазинов")
    if not 0 <= daily_update_percent <= 100 or days > 49990:
        raise SystemExit("Доля обновлений должна быть от 0 до 100, дней не больше 49990")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise SystemExit("Каталог вывода не пуст; выберите новый пустой каталог")
    output.mkdir(parents=True, exist_ok=True)
    size = min(4000, (99990 // days) // 2)
    store_ids = ["103"] + [f"S{i:03d}" for i in range(2, stores + 1)]
    files = []
    rows_total = {kind: 0 for kind in HEADERS}
    # Each part contains complete histories of a contiguous range of product IDs.
    for part_index, begin in enumerate(range(0, products, size)):
        part = f"R{part_index:08d}"
        handles, writers, paths, counts = {}, {}, {}, {}
        for kind in HEADERS:
            folder = output / kind
            folder.mkdir(exist_ok=True)
            path = folder / f"{part}.csv"
            handle = path.open("w", encoding="utf-8", newline="")
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADERS[kind])
            handles[kind], writers[kind], paths[kind], counts[kind] = handle, writer, path, 0
        def add(kind, row, writers=writers, counts=counts):
            writers[kind].writerow(row)
            counts[kind] += 1
        duplicate_label = None
        for index in range(begin, min(begin + size, products)):
            product = "45002" if index == 0 else f"P{index:09d}"
            store = store_ids[index % stores]
            sentinel_index = stores if stores < products and index % stores == 0 else index % stores
            sentinel = index == sentinel_index
            first_day = index % days
            price_cents = 1000 + ((index * 7919 + seed * 104729) % 100000)
            for offset in range(first_day, days):
                # A stable integer mixer avoids global random state and permits independent parts.
                mixed = ((index * 2654435761 + offset * 2246822519 + seed * 3266489917) & 0xffffffff)
                if offset != first_day and mixed % 1000000 >= int(daily_update_percent * 10000):
                    continue
                day = start + timedelta(days=offset)
                stamp = datetime.combine(day, time(8), ZONE)
                value = f"{price_cents // 100}.{price_cents % 100:02d}"
                label_value = f"{(price_cents - 500) // 100}.{(price_cents - 500) % 100:02d}" if index % 5 == 0 else value
                printed = (stamp + timedelta(minutes=20)).isoformat(timespec="seconds")
                if index == 0 and start <= date(2026, 4, 1) <= start + timedelta(days=days - 1):
                    if offset != first_day:
                        continue
                    stamp = datetime(2026, 4, 1, 7, 35, tzinfo=ZONE)
                    label_value, value, printed = "119.99", "139.99", datetime(2026, 4, 2, 10, tzinfo=ZONE).isoformat(timespec="seconds")
                    add("complaints", ["C-003", store, product, "2026-04-01T19:20:00+03:00", "Цена на ценнике ниже, кассир долго разбирался"])
                label_row = [store, product, label_value, "promo" if index % 9 == 0 else "regular", stamp.isoformat(timespec="seconds"), "" if index == 2 else printed, "synthetic"]
                add("labels", label_row)
                add("cash_prices", [store, product, value, stamp.isoformat(timespec="seconds"), f"PL-{store}"])
                if part_index == 0 and index == min(1, products - 1) and offset == first_day:
                    duplicate_label = label_row
            if sentinel:
                for offset in range(days):
                    stamp = datetime.combine(start + timedelta(days=offset), time(12), ZONE).isoformat(timespec="seconds")
                    add("labels", [store, product, "10.00", "regular", stamp, "", "synthetic"])
                    add("cash_prices", [store, product, "10.00", stamp, f"PL-{store}"])
        if part_index == 0:
            add("labels", duplicate_label.copy())
            error_store, error_product = duplicate_label[0], duplicate_label[1]
            error_stamp = datetime.combine(start + timedelta(days=days - 1), time(21), ZONE).isoformat(timespec="seconds")
            add("labels", [error_store, error_product, "bad-price", "regular", error_stamp, "", "synthetic"])
            add("labels", [error_store, error_product, "10.00", "regular", "invalid-date", "", "synthetic"])
            add("labels", [error_store, error_product, "10.00", "regular", error_stamp, "", ""])
            if stores >= 3:
                wave_time = datetime.combine(start, time(15), ZONE)
                for wave_store in store_ids[:3]:
                    stamp = wave_time.isoformat(timespec="seconds")
                    printed = (wave_time + timedelta(minutes=20)).isoformat(timespec="seconds")
                    add("labels", [wave_store, "45002", "100.00", "regular", stamp, printed, "synthetic"])
                    add("cash_prices", [wave_store, "45002", "120.00", stamp, "PL-WAVE"])
                    add("complaints", [f"WAVE-{wave_store}", wave_store, "45002", (wave_time + timedelta(minutes=40)).isoformat(timespec="seconds"), "Расхождение цены"])
        for kind, handle in handles.items():
            handle.close()
            path = paths[kind]
            if counts[kind] == 0:
                path.unlink()
                continue
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            files.append({"path": path.relative_to(output).as_posix(), "kind": kind,
                          "part_id": part, "rows": counts[kind], "bytes": path.stat().st_size,
                          "sha256": digest.hexdigest()})
            rows_total[kind] += counts[kind]
    as_of = datetime.combine(start + timedelta(days=days - 1), time(23, 59, 59), ZONE)
    manifest = {"profile": "large", "profile_version": 1, "partition_scheme": "range-v1",
                "part_size": size, "seed": seed, "timezone": "Europe/Moscow", "start": start.isoformat(),
                "days": days, "stores": stores, "products": products, "delimiter": ",", "encoding": "utf-8",
                "daily_update_percent": daily_update_percent, "as_of": as_of.isoformat(),
                "print_delay_minutes": 120, "files": files}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    expectations = {"profile": "large", "origin": "Синтетические данные", "catalog_products": products,
                    "network_store_ids": store_ids, "partition_scheme": "range-v1"}
    (output / "expectations.json").write_text(json.dumps(expectations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = verify_generated(output, manifest)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
