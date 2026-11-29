"""Case, demo and large source profiles. CSV bytes are deterministic for a seed."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from scripts.generate_data import HEADERS, generate, generate_sources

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
        stores=5,
        products=150,
        files=files,
        extra={
            "note": "Синтетические данные. XLSX рядом — для показа, CSV — для проверки байтов.",
            "incident": {"price_list": "PL-WAVE", "stores": ["S001", "S002", "S003", "S004", "S005"], "product_id": "P0150"},
            "shift_plan": {"store_id": "S001", "positions": 12},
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
        products=4,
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


def write_large(*args, **kwargs):
    from scripts.large_profile import write_large as generate_large

    return generate_large(*args, **kwargs)
