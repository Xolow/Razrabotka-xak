"""Case, demo and large source profiles. CSV bytes are deterministic for a seed."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from price_control.parts import AUDIT_PART, part_key
from scripts.generate_data import HEADERS, generate, generate_sources

MOSCOW = ZoneInfo("Europe/Moscow")
PROFILE_VERSION = 1
ROOT = Path(__file__).resolve().parents[1]


def write_demo(output: Path, seed: int = 42) -> None:
    generate(output, seed)
    sources = generate_sources(seed)
    output.mkdir(parents=True, exist_ok=True)
    files = []
    for name in HEADERS:
        filename, payload = sources[name]
        path = output / filename
        path.write_bytes(payload)
        files.append(_file_record(path, name, part_id="", root=output))
    _write_sidecar(
        output,
        profile="demo",
        seed=seed,
        timezone="Europe/Moscow",
        start="2026-01-05",
        days=7,
        stores=3,
        products=60,
        files=files,
        extra={
            "note": "Синтетические данные. XLSX рядом — для показа, CSV — для проверки байтов.",
            "incident": {"price_list": "PL-WAVE", "stores": ["I01", "I02", "I03", "I04", "I05"]},
            "shift_plan": {"store_id": "PLAN", "positions": 12},
            "quality": {
                "sparse_store": "Q1",
                "full_store": "Q2",
                "later_store": "Q3",
                "day": "2026-01-06",
                "observed": 4,
                "comparable": 1,
                "coverage": 0.25,
            },
        },
    )


def write_case(output: Path, seed: int = 42) -> None:
    """Copy the screenshot fixture. The seed is recorded and does not change the bytes."""
    source = ROOT / "tests" / "fixtures" / "case_min"
    output.mkdir(parents=True, exist_ok=True)
    files = []
    for name in HEADERS:
        payload = (source / f"{name}.csv").read_bytes()
        path = output / f"{name}.csv"
        path.write_bytes(payload)
        files.append(_file_record(path, name, part_id="", root=output))
    _write_sidecar(
        output,
        profile="case",
        seed=seed,
        timezone="Europe/Moscow",
        start="2026-04-01",
        days=2,
        stores=3,
        products=3,
        files=files,
        extra={
            "origin": "Синтетический пример кейса, без персональных данных.",
            "control": {
                "store_id": "103",
                "product_id": "45002",
                "label": "119.99",
                "cash": "139.99",
                "complaint_time": "2026-04-01T19:20:00+03:00",
                "printed_at": "2026-04-02T10:00:00+03:00",
                "difference": "20.00",
            },
        },
    )


class _Sink:
    """Keep one store's part files open. Later stories append without rewriting."""

    def __init__(self, output: Path, counts: dict, *, append: bool):
        self.output = output
        self.counts = counts
        self.append = append
        self.handles: dict[tuple[str, str], tuple] = {}

    def add(self, kind: str, part: str, row: list) -> None:
        key = (kind, part)
        writer = self.handles.get(key)
        if writer is None:
            path = self.output / kind / f"{part}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            exists = path.exists() and path.stat().st_size > 0
            mode = "a" if self.append or exists else "w"
            handle = path.open(mode, encoding="utf-8", newline="")
            writer = csv.writer(handle, lineterminator="\n")
            if mode == "w" or not exists:
                writer.writerow(HEADERS[kind])
            self.handles[key] = (handle, writer)
        self.handles[key][1].writerow(row)
        self.counts[key] += 1

    def close(self) -> None:
        for handle, _writer in self.handles.values():
            handle.close()
        self.handles.clear()


_SINK: _Sink | None = None


def write_large(
    output: Path,
    *,
    seed: int,
    stores: int,
    products: int,
    days: int,
    start: date,
    daily_update_percent: float,
) -> None:
    if min(stores, products, days) < 1:
        raise SystemExit("Число магазинов, товаров и дней должно быть положительным")
    if not 0 <= daily_update_percent <= 100:
        raise SystemExit("Доля дневных обновлений должна быть от 0 до 100")
    output.mkdir(parents=True, exist_ok=True)
    for kind in HEADERS:
        folder = output / kind
        if folder.exists():
            for child in folder.glob("*.csv"):
                child.unlink()
        folder.mkdir(parents=True, exist_ok=True)
    store_ids = _store_ids(stores)
    per_store = max(1, products // stores)
    buckets = max(1, (per_store + 4999) // 5000)
    days_list = [start + timedelta(days=offset) for offset in range(days)]
    counts: dict[tuple[str, str], int] = defaultdict(int)
    sample: dict[str, tuple] = {}
    catalog_products = 0
    global _SINK
    quality = set(_quality_indexes(stores, products))
    for store_index, store in enumerate(store_ids):
        _SINK = _Sink(output, counts, append=False)
        seen_days: set[date] = set()
        for index in range(products):
            if not _assigned(index, store_index, stores):
                continue
            product = _product_id(index)
            if _emit_special(
                counts,
                output,
                buckets,
                store_ids,
                store_index,
                store,
                index,
                product,
                days_list,
                seed,
                seen_days,
                sample,
                daily_update_percent,
                stores,
                products,
            ):
                catalog_products += 1
                continue
            _emit_generated(
                counts,
                output,
                buckets,
                store,
                product,
                days_list[1:] if store_index == stores - 1 and index not in quality else days_list,
                seed,
                seen_days,
                sample,
                daily_update_percent,
                match_store=_is_match_store(store_index, stores),
                day_offset=1 if store_index == stores - 1 and index not in quality else 0,
            )
            catalog_products += 1
        _fill_days(
            counts, output, buckets, store, days_list, seen_days, seed, store_index, stores, products
        )
        _SINK.close()
        if store_index == 0 or store_index % 10 == 0:
            print(f"магазин {store_index + 1}/{stores}", flush=True)
    _SINK = _Sink(output, counts, append=True)
    _emit_network_stories(
        counts, output, buckets, store_ids, days_list, seed, stores, products, sample
    )
    _emit_errors(counts, output, sample, buckets, store_ids)
    _SINK.close()
    files = []
    for kind in HEADERS:
        folder = output / kind
        for path in sorted(folder.glob("*.csv")):
            part = path.stem
            files.append(_file_record(path, kind, part_id=part, root=output))
    as_of = datetime.combine(days_list[-1], datetime.min.time(), tzinfo=MOSCOW) + timedelta(
        hours=23, minutes=59, seconds=59
    )
    _write_sidecar(
        output,
        profile="large",
        seed=seed,
        timezone="Europe/Moscow",
        start=start.isoformat(),
        days=days,
        stores=stores,
        products=products,
        files=files,
        extra={
            "origin": "Синтетические данные, без персональных данных.",
            "buckets": buckets,
            "daily_update_percent": daily_update_percent,
            "catalog_pairs_written": catalog_products,
            "as_of": as_of.isoformat(timespec="seconds"),
            "print_delay_minutes": 120,
            "network_store_ids": store_ids,
            "control": {
                "store_id": "103",
                "product_id": "45002",
                "label": "119.99",
                "cash": "139.99",
            },
        },
    )
    print(f"готово: {output}", flush=True)


def _store_ids(stores: int) -> list[str]:
    ids = ["103"]
    number = 2
    while len(ids) < stores:
        ids.append(f"S{number:03d}")
        number += 1
    return ids


def _product_id(index: int) -> str:
    if index == 0:
        return "45002"
    return f"P{index:07d}"


def _assigned(index: int, store_index: int, stores: int) -> bool:
    primary = index % stores
    if primary == store_index:
        return True
    if index % 5 == 0 and stores > 1:
        secondary = (primary + 1 + (index % (stores - 1))) % stores
        return secondary == store_index
    return False


def _is_match_store(store_index: int, stores: int) -> bool:
    return stores >= 3 and store_index == stores - 2


def _quality_indexes(stores: int, products: int) -> list[int]:
    found = []
    index = stores - 1
    while len(found) < 4 and index < products:
        found.append(index)
        index += stores
    return found


def _emit_special(
    counts,
    output,
    buckets,
    store_ids,
    store_index,
    store,
    index,
    product,
    days_list,
    seed,
    seen_days,
    sample,
    percent,
    stores,
    products,
) -> bool:
    if store == "103" and product == "45002" and _covers(days_list, date(2026, 4, 1)):
        _control_rows(counts, output, buckets, seen_days, sample)
        return True
    quality = _quality_indexes(stores, products)
    if store_index == stores - 1 and index in quality and len(quality) == 4:
        slot = quality.index(index)
        _quality_row(counts, output, buckets, store, product, days_list, slot, seen_days, seed, percent)
        return True
    return False


def _covers(days_list, moment: date) -> bool:
    return days_list[0] <= moment <= days_list[-1]


def _control_rows(counts, output, buckets, seen_days, sample) -> None:
    part = part_key("103", "45002", buckets)
    label = ["103", "45002", "119.99", "regular", "2026-04-01T07:35:00+03:00", "2026-04-02T10:00:00+03:00", "журнал цен"]
    cash = ["103", "45002", "139.99", "2026-04-01T07:00:00+03:00", "PL-103"]
    complaint = ["C-003", "103", "45002", "2026-04-01T19:20:00+03:00", "Синтетическое обращение для примера кейса"]
    _add(counts, output, "labels", part, label)
    _add(counts, output, "cash_prices", part, cash)
    _add(counts, output, "complaints", part, complaint)
    sample["control_label"] = (part, label)
    seen_days.add(date(2026, 4, 1))


def _quality_row(counts, output, buckets, store, product, days_list, slot, seen_days, seed, percent) -> None:
    part = part_key(store, product, buckets)
    day = days_list[0]
    moment = _at(day, 10, 0)
    if slot == 0:
        _add(counts, output, "labels", part, [store, product, "10.00", "regular", moment, _at(day, 10, 20), "synthetic"])
    elif slot == 1:
        _add(counts, output, "cash_prices", part, [store, product, "10.00", moment, "PL-Q"])
    elif slot == 2:
        _add(counts, output, "labels", part, [store, product, "15.00", "regular", moment, _at(day, 10, 20), "synthetic"])
        _add(counts, output, "cash_prices", part, [store, product, "15.00", moment, "PL-Q"])
        _add(counts, output, "cash_prices", part, [store, product, "16.00", moment, "PL-Q"])
    else:
        _add(counts, output, "labels", part, [store, product, "20.00", "regular", moment, _at(day, 10, 20), "synthetic"])
        _add(counts, output, "cash_prices", part, [store, product, "20.00", moment, "PL-Q"])
    seen_days.add(day)
    for later in days_list[1:]:
        _emit_generated(
            counts,
            output,
            buckets,
            store,
            product,
            [later],
            seed,
            seen_days,
            {},
            percent,
            match_store=True,
            force_day=later,
        )


def _emit_generated(
    counts,
    output,
    buckets,
    store,
    product,
    days_list,
    seed,
    seen_days,
    sample,
    percent,
    *,
    match_store: bool,
    force_day: date | None = None,
    day_offset: int = 0,
) -> None:
    part = part_key(store, product, buckets)
    for position, day in enumerate(days_list):
        offset = day_offset + position
        if force_day is not None and day != force_day:
            continue
        if position and not _updates(seed, store, product, offset, percent):
            continue
        cash = _money(seed, store, product, offset, "cash")
        label = cash if match_store or not _mismatch(seed, store, product, offset) else _shifted(cash)
        moment = _at(day, 8, _minute(seed, store, product, offset))
        printed = "" if _flag(seed, store, product, offset, "blank") else _at(day, 8, (_minute(seed, store, product, offset) + 20) % 60)
        label_type = "promo" if _flag(seed, store, product, offset, "promo") else "regular"
        label_row = [store, product, label, label_type, moment, printed, "synthetic"]
        cash_row = [store, product, cash, moment, f"PL-{store}"]
        _add(counts, output, "labels", part, label_row)
        _add(counts, output, "cash_prices", part, cash_row)
        if sample is not None:
            sample.setdefault("label", (part, label_row))
            sample.setdefault("cash", (part, cash_row))
        if _mismatch(seed, store, product, offset) and _flag(seed, store, product, offset, "complaint"):
            text = "Вымышленное обращение о расхождении цен"
            if _flag(seed, store, product, offset, "quote"):
                text = 'Цена на полке «другая», кассир сказал "так в системе".\nПроверьте, пожалуйста.'
            _add(
                counts,
                output,
                "complaints",
                part,
                [f"C-{store}-{product}-{offset}", store, product, _at(day, 12, 0), text],
            )
        seen_days.add(day)


def _fill_days(counts, output, buckets, store, days_list, seen_days, seed, store_index, stores, products) -> None:
    missing = [day for day in days_list if day not in seen_days]
    if not missing:
        return
    index = store_index
    if index >= products:
        index = 0
    product = _product_id(index)
    if store == "103" and product == "45002" and products > stores:
        product = _product_id(stores)
    for day in missing:
        _emit_generated(
            counts,
            output,
            buckets,
            store,
            product,
            [day],
            seed,
            seen_days,
            None,
            100,
            match_store=True,
            force_day=day,
        )


def _emit_network_stories(counts, output, buckets, store_ids, days_list, seed, stores, products, sample) -> None:
    if stores >= 8 and products > 10 and len(days_list) >= 1:
        day = days_list[min(14, len(days_list) - 1)]
        anchor = datetime(day.year, day.month, day.day, 12, 0, tzinfo=MOSCOW)
        from price_control.rules import window_bounds

        start, end = window_bounds(anchor, 60)
        product = _product_id(10)
        for index in range(5):
            moment = (start + timedelta(minutes=5 + index * 8)).astimezone(MOSCOW).isoformat(timespec="seconds")
            store = store_ids[index]
            part = part_key(store, product, buckets)
            _add(counts, output, "labels", part, [store, product, "100.00", "regular", moment, "", "synthetic"])
            _add(counts, output, "cash_prices", part, [store, product, "120.00", moment, "PL-WAVE"])
        repeat = (start + timedelta(minutes=12)).astimezone(MOSCOW).isoformat(timespec="seconds")
        part = part_key(store_ids[0], product, buckets)
        _add(counts, output, "labels", part, [store_ids[0], product, "110.00", "regular", repeat, "", "synthetic"])
        other = (start + timedelta(minutes=6)).astimezone(MOSCOW).isoformat(timespec="seconds")
        opposite = (start + timedelta(minutes=7)).astimezone(MOSCOW).isoformat(timespec="seconds")
        outside = end.astimezone(MOSCOW).isoformat(timespec="seconds")
        for store, price, price_list, moment in (
            (store_ids[5], "120.00", "PL-OTHER", other),
            (store_ids[6], "80.00", "PL-WAVE", opposite),
            (store_ids[7], "120.00", "PL-WAVE", outside),
        ):
            part = part_key(store, product, buckets)
            _add(counts, output, "labels", part, [store, product, "100.00", "regular", moment, "", "synthetic"])
            _add(counts, output, "cash_prices", part, [store, product, price, moment, price_list])
    if stores >= 50 and _covers(days_list, date(2026, 4, 1)):
        product = _product_id(stores if stores < products else 1)
        part = part_key("103", product, buckets)
        moment = "2026-03-31T12:00:00+03:00"
        _add(counts, output, "labels", part, ["103", product, "50.00", "regular", moment, moment, "synthetic"])
        _add(counts, output, "cash_prices", part, ["103", product, "50.00", moment, "PL-103"])
    if len(days_list) >= 2:
        day = days_list[len(days_list) // 2]
        edge = datetime(day.year, day.month, day.day, tzinfo=MOSCOW)
        product = _product_id(2 if products > 2 else 0)
        store = store_ids[2 % stores]
        part = part_key(store, product, buckets)
        for shift, price in ((-1, "11.00"), (0, "12.00"), (1, "13.00")):
            moment = (edge + timedelta(seconds=shift)).isoformat(timespec="seconds")
            _add(counts, output, "cash_prices", part, [store, product, price, moment, f"PL-{store}"])
        _add(
            counts,
            output,
            "labels",
            part,
            [store, product, "11.00", "regular", (edge - timedelta(hours=1)).isoformat(timespec="seconds"), "", "synthetic"],
        )


def _emit_errors(counts, output, sample, buckets: int, store_ids: list[str]) -> None:
    if "control_label" in sample:
        part, row = sample["control_label"]
        _add(counts, output, "labels", part, list(row))
    if len(store_ids) > 1:
        noisy = store_ids[1]
        noisy_part = part_key(noisy, "CONFLICT-P", buckets)
        clean_part = part_key(store_ids[0], "CONFLICT-P", buckets)
        _add(counts, output, "labels", noisy_part, [noisy, "CONFLICT-P", "10.00", "regular", "2026-04-04T08:00:00+03:00", "", "synthetic"])
        _add(counts, output, "cash_prices", noisy_part, [noisy, "CONFLICT-P", "10.00", "2026-04-04T08:00:00+03:00", f"PL-{noisy}"])
        _add(counts, output, "cash_prices", noisy_part, [noisy, "CONFLICT-P", "12.00", "2026-04-04T08:00:00+03:00", f"PL-{noisy}"])
        _add(counts, output, "labels", clean_part, ["103", "CONFLICT-P", "10.00", "regular", "2026-04-04T09:00:00+03:00", "2026-04-04T09:10:00+03:00", "synthetic"])
        _add(counts, output, "cash_prices", clean_part, ["103", "CONFLICT-P", "10.00", "2026-04-04T09:00:00+03:00", "PL-103"])
    _add(counts, output, "labels", AUDIT_PART, ["", "BAD-EMPTY", "10.00", "regular", "2026-04-01T08:00:00+03:00", "", "synthetic"])
    _add(counts, output, "labels", AUDIT_PART, ["103", "BAD-PRICE", "bad-price", "regular", "2026-04-01T08:00:00+03:00", "", "synthetic"])
    _add(counts, output, "labels", AUDIT_PART, ["103", "BAD-DATE", "10.00", "regular", "not-a-date", "", "synthetic"])
    _add(counts, output, "cash_prices", AUDIT_PART, ["103", "BAD-SIGN", "-1.00", "2026-04-01T08:00:00+03:00", "synthetic"])
    quote_part = sample["control_label"][0] if "control_label" in sample else part_key("103", "45002", buckets)
    _add(
        counts,
        output,
        "complaints",
        quote_part,
        ["QUOTE-1", "103", "45002", "2026-04-03T12:00:00+03:00", 'Текст с "кавычками" и\nпереносом'],
    )


def _add(counts, output: Path, kind: str, part: str, row: list) -> None:
    if _SINK is None:
        raise RuntimeError("приёмник CSV не открыт")
    _SINK.add(kind, part, row)


def _at(day: date, hour: int, minute: int) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=MOSCOW).isoformat(timespec="seconds")


def _digest(seed, *parts) -> bytes:
    return hashlib.sha256("|".join(str(part) for part in (seed, *parts)).encode()).digest()


def _money(seed, store, product, day, salt) -> str:
    number = 1_000 + int.from_bytes(_digest(seed, store, product, day, salt)[:3], "big") % 2_000_000
    return f"{number // 100}.{number % 100:02d}"


def _shifted(cash: str) -> str:
    whole, fraction = cash.split(".")
    value = int(whole) * 100 + int(fraction) + 500
    return f"{value // 100}.{value % 100:02d}"


def _minute(seed, store, product, day) -> int:
    return _digest(seed, store, product, day, "minute")[0] % 60


def _flag(seed, store, product, day, salt) -> bool:
    return _digest(seed, store, product, day, salt)[0] % 7 == 0


def _mismatch(seed, store, product, day) -> bool:
    return _digest(seed, store, product, day, "diff")[0] % 5 == 0


def _updates(seed, store, product, day, percent: float) -> bool:
    return _digest(seed, store, product, day, "update")[0] < percent * 2.55


def _file_record(path: Path, kind: str, *, part_id: str, root: Path) -> dict:
    payload = path.read_bytes()
    rows = 0
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for _row in reader:
            rows += 1
    return {
        "path": path.relative_to(root).as_posix(),
        "kind": kind,
        "part_id": part_id,
        "rows": rows,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def _write_sidecar(output, *, profile, seed, timezone, start, days, stores, products, files, extra) -> None:
    manifest = {
        "profile": profile,
        "profile_version": PROFILE_VERSION,
        "seed": seed,
        "timezone": timezone,
        "start": start,
        "days": days,
        "stores": stores,
        "products": products,
        "delimiter": ",",
        "encoding": "utf-8",
        "files": files,
        **{key: value for key, value in extra.items() if key in {"buckets", "daily_update_percent", "as_of", "print_delay_minutes"}},
    }
    expectations = {
        "profile": profile,
        "profile_version": PROFILE_VERSION,
        "origin": "Синтетические данные, без персональных данных.",
        **extra,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "expectations.json").write_text(
        json.dumps(expectations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = _verify(output, manifest)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not report["ok"]:
        raise SystemExit("Сверка манифеста не сошлась: " + "; ".join(report["errors"]))


def _verify(output: Path, manifest: dict) -> dict:
    errors = []
    stores = set()
    products = set()
    kinds = defaultdict(int)
    first = None
    last = None
    for item in manifest["files"]:
        path = output / item["path"]
        if not path.is_file():
            errors.append(f"нет файла {item['path']}")
            continue
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != item["sha256"] or len(payload) != item["bytes"]:
            errors.append(f"контрольная сумма {item['path']}")
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            expected = list(HEADERS[item["kind"]])
            if header != expected:
                errors.append(f"заголовок {item['path']}")
            count = 0
            for row in reader:
                count += 1
                if item["kind"] in {"labels", "cash_prices"} and len(row) >= 2 and row[0] and row[1]:
                    stores.add(row[0])
                    products.add(row[1])
                if item["kind"] == "labels" and len(row) > 4 and "T" in row[4]:
                    moment = row[4][:10]
                    first = moment if first is None or moment < first else first
                    last = moment if last is None or moment > last else last
            kinds[item["kind"]] += count
            if count != item["rows"]:
                errors.append(f"число строк {item['path']}: {count} вместо {item['rows']}")
    return {
        "ok": not errors,
        "errors": errors,
        "rows": dict(kinds),
        "stores": len(stores),
        "products_in_price_files": len(products),
        "first_label_day": first,
        "last_label_day": last,
        "verified_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
