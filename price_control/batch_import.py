"""Import a manifest as one batch, part by part, and resume after a failure.

Browser uploads keep their size limits. This command is the path for the large profile.
Rows are inserted in chunks. `--compare-inserts` times those chunks against COPY.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select, text

from price_control.analysis import analyze
from price_control.inputs import HEADERS, parse_part_files
from price_control.parts import AUDIT_PART, part_key
from price_control.service import batch_statistics, write_part
from price_control.settings import database_url
from price_control.storage import (
    Batch,
    Check,
    Database,
    ImportIssue,
    ManifestJob,
    ManifestPart,
    PairBlock,
    PairState,
    QualityDay,
    SourceRow,
)


class ManifestError(ValueError):
    pass


def fingerprint_manifest(manifest: dict, timezone: str, as_of: str, delay: int) -> str:
    files = [
        (item["path"], item["sha256"], item["rows"])
        for item in sorted(manifest["files"], key=lambda item: item["path"])
    ]
    payload = json.dumps(
        {
            "files": files,
            "timezone": timezone,
            "as_of": as_of,
            "print_delay_minutes": delay,
            "profile_version": manifest.get("profile_version", 1),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def load_manifest(path: Path) -> tuple[dict, Path]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("profile_version") != 1:
        raise ManifestError("Неподдерживаемая версия профиля")
    if not manifest.get("files"):
        raise ManifestError("В манифесте нет файлов")
    return manifest, path.parent


def verify_files(manifest: dict, root: Path) -> None:
    for item in manifest["files"]:
        file_path = root / item["path"]
        if not file_path.is_file():
            raise ManifestError(f"Нет файла {item['path']}")
        payload = file_path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != item["sha256"] or len(payload) != item["bytes"]:
            raise ManifestError(f"Контрольная сумма не сходится: {item['path']}")
        with file_path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if header != list(HEADERS[item["kind"]]):
                raise ManifestError(f"Неверный заголовок: {item['path']}")
            count = sum(1 for _row in reader)
        if count != item["rows"]:
            raise ManifestError(f"Число строк не сходится: {item['path']}")


def group_parts(manifest: dict) -> list[str]:
    return sorted({item["part_id"] for item in manifest["files"]})


def complaint_marks(manifest: dict, root: Path) -> dict[str, dict[int, str]]:
    """The earliest complaint with a case_id is kept. Later copies are marked."""
    seen: dict[str, tuple] = {}
    marks: dict[str, dict[int, str]] = defaultdict(dict)
    files = [item for item in manifest["files"] if item["kind"] == "complaints"]
    for item in sorted(files, key=lambda entry: entry["path"]):
        path = root / item["path"]
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                number = reader.line_num
                case_id = (row.get("case_id") or "").strip()
                payload = tuple((row.get(column) or "").strip() for column in HEADERS["complaints"])
                if not case_id:
                    continue
                if case_id not in seen:
                    seen[case_id] = (payload, item["part_id"], number)
                    continue
                previous, first_part, first_number = seen[case_id]
                code = "duplicate" if previous == payload else "conflict"
                marks[item["part_id"]][number] = code
                if code == "conflict":
                    marks[first_part][first_number] = "conflict"
    return marks


def _part_files(manifest: dict, root: Path, part: str) -> dict[str, Path]:
    found = {}
    for item in manifest["files"]:
        if item["part_id"] == part:
            found[item["kind"]] = root / item["path"]
    for kind in HEADERS:
        if kind not in found:
            empty = root / "_empty" / f"{part}-{kind}.csv"
            empty.parent.mkdir(parents=True, exist_ok=True)
            if not empty.exists():
                empty.write_text(",".join(HEADERS[kind]) + "\n", encoding="utf-8")
            found[kind] = empty
    return found


def _check_partition(dataset, part: str, buckets: int | None) -> None:
    if part == AUDIT_PART or not buckets:
        return
    for row in (*dataset.labels, *dataset.cash_prices, *dataset.complaints):
        expected = part_key(row.store_id, row.product_id, int(buckets))
        if expected != part:
            raise ManifestError(
                f"Пара {row.store_id}/{row.product_id} лежит в части {part}, ожидалась {expected}"
            )


def test_database_url() -> str:
    url = database_url()
    head, _name = url.rsplit("/", 1)
    return head + "/price_control_test"


async def import_manifest(manifest_path: Path, *, database: str | None = None) -> str:
    manifest, root = load_manifest(manifest_path)
    verify_files(manifest, root)
    timezone = manifest.get("timezone") or "Europe/Moscow"
    delay = int(manifest.get("print_delay_minutes") or 120)
    as_of_text = manifest.get("as_of") or ""
    key = fingerprint_manifest(manifest, timezone, as_of_text, delay)
    cutoff = datetime.fromisoformat(as_of_text) if as_of_text else None
    if cutoff is not None and cutoff.utcoffset() is None:
        raise ManifestError("as_of в манифесте должен содержать смещение часового пояса")
    engine = Database(database or test_database_url())
    try:
        async with engine.sessions() as session:
            existing = await session.scalar(
                select(Batch).where(Batch.fingerprint == key, Batch.published.is_(True))
            )
            if existing is not None:
                return str(existing.id)
            job = await session.scalar(select(ManifestJob).where(ManifestJob.fingerprint == key))
            now = datetime.now(UTC)
            if job is None:
                batch = Batch(
                    fingerprint=key,
                    uploaded_at=now,
                    as_of=cutoff or now,
                    print_delay_minutes=delay,
                    timezone=timezone,
                    counts={"import_mode": "manifest", "parts": 0},
                    metrics={},
                    published=False,
                )
                session.add(batch)
                await session.flush()
                job = ManifestJob(
                    fingerprint=key,
                    batch_id=batch.id,
                    status="running",
                    manifest={"path": str(manifest_path), "part_metrics": {}},
                    created_at=now,
                    updated_at=now,
                )
                session.add(job)
                await session.flush()
                for part in group_parts(manifest):
                    session.add(ManifestPart(job_id=job.id, part_key=part, status="pending"))
            batch_id = job.batch_id
            job_id = job.id
            await session.commit()
        marks = complaint_marks(manifest, root)
        for part in group_parts(manifest):
            await _import_part(
                engine,
                job_id=job_id,
                batch_id=batch_id,
                manifest=manifest,
                root=root,
                part=part,
                timezone=timezone,
                delay=delay,
                cutoff=cutoff,
                marks=marks.get(part, {}),
                buckets=manifest.get("buckets"),
            )
        await _publish(engine, batch_id, job_id)
        return str(batch_id)
    finally:
        await engine.close()


async def _import_part(engine: Database, **kwargs) -> None:
    async with engine.sessions() as session:
        part_row = await session.scalar(
            select(ManifestPart).where(
                ManifestPart.job_id == kwargs["job_id"],
                ManifestPart.part_key == kwargs["part"],
            )
        )
        if part_row is not None and part_row.status == "done":
            return
        batch = await session.get(Batch, kwargs["batch_id"])
        job = await session.get(ManifestJob, kwargs["job_id"])
        try:
            files = _part_files(kwargs["manifest"], kwargs["root"], kwargs["part"])
            dataset = parse_part_files(
                files,
                kwargs["timezone"],
                part_id=kwargs["part"],
                complaint_marks=kwargs["marks"] or None,
            )
            _check_partition(dataset, kwargs["part"], kwargs["buckets"])
            result = analyze(dataset, as_of=kwargs["cutoff"], print_delay_minutes=kwargs["delay"])
            await _clear_part(session, batch.id, kwargs["part"])
            await write_part(session, batch, dataset, result, batch.uploaded_at)
            stored = dict(job.manifest or {})
            metrics = dict(stored.get("part_metrics") or {})
            metrics[kwargs["part"]] = batch_statistics(dataset, result)
            stored["part_metrics"] = metrics
            job.manifest = stored
            job.updated_at = datetime.now(UTC)
            if part_row is not None:
                part_row.status = "done"
                part_row.error_message = None
            await session.commit()
            print(f"часть {kwargs['part']} сохранена", flush=True)
        except Exception as exc:
            await session.rollback()
            failed = await session.scalar(
                select(ManifestPart).where(
                    ManifestPart.job_id == kwargs["job_id"],
                    ManifestPart.part_key == kwargs["part"],
                )
            )
            if failed is not None:
                failed.status = "failed"
                failed.error_message = str(exc)[:500]
                await session.commit()
            raise


async def _clear_part(session, batch_id, part: str) -> None:
    for model in (SourceRow, ImportIssue, Check, QualityDay, PairBlock, PairState):
        await session.execute(delete(model).where(model.batch_id == batch_id, model.part_id == part))


async def _publish(engine: Database, batch_id, job_id) -> None:
    async with engine.sessions() as session:
        batch = await session.get(Batch, batch_id)
        job = await session.get(ManifestJob, job_id)
        counts = {}
        for kind in (*HEADERS,):
            counts[kind] = int(
                await session.scalar(
                    select(func.count()).select_from(SourceRow).where(
                        SourceRow.batch_id == batch_id, SourceRow.kind == kind
                    )
                )
                or 0
            )
        counts["import_issues"] = int(
            await session.scalar(
                select(func.count()).select_from(ImportIssue).where(ImportIssue.batch_id == batch_id)
            )
            or 0
        )
        counts["checks"] = int(
            await session.scalar(
                select(func.count()).select_from(Check).where(Check.batch_id == batch_id)
            )
            or 0
        )
        counts["import_mode"] = "manifest"
        counts["parts"] = int(
            await session.scalar(
                select(func.count()).select_from(ManifestPart).where(
                    ManifestPart.job_id == job_id, ManifestPart.status == "done"
                )
            )
            or 0
        )
        merged: dict[str, dict[str, int]] = {}
        for stats in (job.manifest or {}).get("part_metrics", {}).values():
            for store, values in stats.items():
                slot = merged.setdefault(
                    store, {"complaints": 0, "promo_positions": 0, "promo_mismatches": 0}
                )
                for name in slot:
                    slot[name] += int(values.get(name, 0))
        batch.counts = counts
        batch.metrics = merged
        batch.published = True
        job.status = "succeeded"
        job.updated_at = datetime.now(UTC)
        await session.commit()


async def compare_inserts(database: str, rows: int = 2000) -> dict[str, float]:
    """Time chunked inserts and COPY, then roll both back."""
    engine = Database(database)
    started = time.perf_counter()
    try:
        async with engine.sessions() as session:
            await session.execute(
                text(
                    "CREATE TEMP TABLE insert_probe (n integer, note text) ON COMMIT DROP"
                )
            )
            chunk_started = time.perf_counter()
            for offset in range(0, rows, 500):
                await session.execute(
                    text("INSERT INTO insert_probe (n, note) VALUES (:n, :note)"),
                    [{"n": index, "note": "batch"} for index in range(offset, min(offset + 500, rows))],
                )
            chunk_seconds = time.perf_counter() - chunk_started
            await session.rollback()
        copy_seconds = None
        async with engine.sessions() as session:
            connection = await session.connection()
            raw = await connection.get_raw_connection()
            driver = raw.driver_connection
            await session.execute(text("CREATE TEMP TABLE copy_probe (n integer, note text)"))
            copy_started = time.perf_counter()
            await driver.copy_records_to_table(
                "copy_probe",
                records=[(index, "copy") for index in range(rows)],
                columns=["n", "note"],
            )
            copy_seconds = time.perf_counter() - copy_started
            await session.rollback()
        return {
            "rows": rows,
            "chunk_seconds": round(chunk_seconds, 4),
            "copy_seconds": None if copy_seconds is None else round(copy_seconds, 4),
            "elapsed": round(time.perf_counter() - started, 4),
        }
    finally:
        await engine.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Пакетный импорт манифеста в одну загрузку")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--database", help="URL SQLAlchemy, по умолчанию price_control_test")
    parser.add_argument("--compare-inserts", action="store_true")
    parser.add_argument("--rows", type=int, default=2000)
    args = parser.parse_args()
    if args.compare_inserts:
        result = asyncio.run(compare_inserts(args.database or test_database_url(), args.rows))
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.manifest is None:
        raise SystemExit("Укажите --manifest или --compare-inserts")
    batch_id = asyncio.run(import_manifest(args.manifest, database=args.database))
    print(batch_id)


if __name__ == "__main__":
    main()
