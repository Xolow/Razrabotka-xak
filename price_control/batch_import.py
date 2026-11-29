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
import sqlite3
import tempfile
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text

from price_control.analysis import (
    ANALYSIS_REVISION,
    _last_observation,
    _price_block_times,
    analyze,
)
from price_control.inputs import (
    HEADERS,
    Dataset,
    _date,
    _string,
    normalize_identifier,
    parse_part_files,
)
from price_control.observation import (
    MAX_UNBOUNDED_DAYS,
    ObservationPeriod,
    make_period,
    observation_bounds,
    validate_observations,
)
from price_control.participant_data import (
    participant_period_from_hashes,
    resolve_participant_period,
)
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
    SourceRow,
)


class ManifestError(ValueError):
    pass


class _HashedCsvLines:
    """Yield decoded physical lines while hashing the same bytes once."""

    def __init__(self, binary):
        self.binary = binary
        self.digest = hashlib.sha256()
        self.size = 0

    def __iter__(self):
        for line_number, raw in enumerate(self.binary):
            self.digest.update(raw)
            self.size += len(raw)
            yield raw.decode("utf-8-sig" if line_number == 0 else "utf-8")


MANIFEST_IMPORT_REVISION = 4


def fingerprint_manifest(
    manifest: dict,
    timezone: str,
    as_of: str,
    delay: int,
    period: ObservationPeriod | None = None,
) -> str:
    if period is None:
        try:
            period = make_period(manifest.get("observation_from"), manifest.get("observation_to"))
        except ValueError as exc:
            raise ManifestError(str(exc)) from exc
    if as_of:
        parsed_as_of = datetime.fromisoformat(as_of)
        if parsed_as_of.utcoffset() is None:
            raise ManifestError("as_of в манифесте должен содержать смещение часового пояса")
        as_of = parsed_as_of.astimezone(UTC).isoformat(timespec="microseconds")
    files = [
        (item["path"], item["sha256"], item["rows"])
        for item in sorted(manifest["files"], key=lambda item: item["path"])
    ]
    payload = json.dumps(
        {
            "files": files,
            "timezone": timezone,
            "as_of": as_of,
            "observation_period": period.payload() if period is not None else None,
            "print_delay_minutes": delay,
            "analysis_semantics_version": ANALYSIS_REVISION,
            "manifest_import_semantics_version": MANIFEST_IMPORT_REVISION,
            "profile_version": manifest.get("profile_version", 1),
            "partition_scheme": manifest.get("partition_scheme", "hash-v1"),
            "part_size": manifest.get("part_size"),
            "buckets": manifest.get("buckets"),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _manifest_print_delay(manifest: dict) -> int:
    value = manifest.get("print_delay_minutes")
    return 120 if value is None else int(value)


def _cutoff_for_attempt(
    requested: datetime | None,
    persisted: datetime | None = None,
    *,
    now: datetime | None = None,
) -> datetime:
    """Choose one UTC cutoff and reuse the stored cutoff on implicit-cutoff resumes."""
    chosen = requested or persisted or now or datetime.now(UTC)
    if chosen.utcoffset() is None:
        raise ManifestError("as_of должен содержать смещение часового пояса")
    return chosen.astimezone(UTC)


def load_manifest(path: Path) -> tuple[dict, Path]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("profile_version") != 1:
        raise ManifestError("Неподдерживаемая версия профиля")
    if not manifest.get("files"):
        raise ManifestError("В манифесте нет файлов")
    return manifest, path.parent


def _is_participant_manifest(by_part: dict[str, dict[str, dict]]) -> bool:
    if len(by_part) != 1:
        return False
    only_part = next(iter(by_part.values()))
    return (
        participant_period_from_hashes({kind: item["sha256"] for kind, item in only_part.items()})
        is not None
    )


def _manifest_period(
    manifest: dict, by_part: dict[str, dict[str, dict]]
) -> ObservationPeriod | None:
    try:
        requested = make_period(manifest.get("observation_from"), manifest.get("observation_to"))
        known = None
        if len(by_part) == 1:
            only_part = next(iter(by_part.values()))
            known = participant_period_from_hashes(
                {kind: item["sha256"] for kind, item in only_part.items()}
            )
        return resolve_participant_period(requested, known)
    except (TypeError, ValueError) as exc:
        raise ManifestError(str(exc)) from exc


def verify_files(manifest: dict, root: Path) -> dict[str, dict[str, dict]]:
    """Stream-verify files and build O(files) lookup by part and source kind."""
    by_part: dict[str, dict[str, dict]] = defaultdict(dict)
    for item in manifest["files"]:
        kind = item.get("kind")
        if kind not in HEADERS or kind in by_part[item["part_id"]]:
            raise ManifestError(f"Повтор или неизвестный источник в манифесте: {item.get('path')}")
        by_part[item["part_id"]][kind] = item
        file_path = root / item["path"]
        if not file_path.is_file():
            raise ManifestError(f"Нет файла {item['path']}")
        with file_path.open("rb") as binary:
            lines = _HashedCsvLines(binary)
            reader = csv.reader(lines)
            header = next(reader, None)
            if header != list(HEADERS[item["kind"]]):
                raise ManifestError(f"Неверный заголовок: {item['path']}")
            count = sum(1 for _row in reader)
        if lines.digest.hexdigest() != item["sha256"] or lines.size != item["bytes"]:
            raise ManifestError(f"Контрольная сумма не сходится: {item['path']}")
        if count != item["rows"]:
            raise ManifestError(f"Число строк не сходится: {item['path']}")
    return by_part


def group_parts(manifest: dict) -> list[str]:
    return sorted({item["part_id"] for item in manifest["files"]})


def complaint_marks(
    manifest: dict,
    root: Path,
    *,
    needed_parts: set[str] | None = None,
    period: ObservationPeriod | None = None,
    participant: bool = False,
) -> dict[str, dict[int, str]]:
    """Find cross-part duplicate/conflicting cases with bounded in-memory state.

    A temporary SQLite index holds one normalized payload per distinct case id.
    Timestamp parsing follows the ordinary parser, so equivalent offsets compare
    equal. The returned marks are bounded by duplicate/conflicting rows only.
    """
    marks: dict[str, dict[int, str]] = defaultdict(dict)
    timezone = manifest.get("timezone") or "Europe/Moscow"
    zone = ZoneInfo(timezone)
    with tempfile.TemporaryDirectory(prefix="price-control-dedup-") as temp_dir:
        db = sqlite3.connect(Path(temp_dir) / "complaints.sqlite3")
        try:
            db.execute(
                "CREATE TABLE seen (case_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                "part_id TEXT NOT NULL, row_number INTEGER NOT NULL)"
            )
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            files = sorted(
                (item for item in manifest["files"] if item["kind"] == "complaints"),
                key=lambda entry: entry["path"],
            )
            for item in files:
                path = root / item["path"]
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    reader = csv.reader(handle)
                    header = next(reader, None)
                    if header != list(HEADERS["complaints"]):
                        raise ManifestError(f"Неверный заголовок: {item['path']}")
                    for values in reader:
                        number = reader.line_num
                        if not any(str(value).strip() for value in values):
                            continue
                        raw = {
                            field: values[index] if index < len(values) else None
                            for index, field in enumerate(HEADERS["complaints"])
                        }
                        try:
                            cleaned = {
                                field: _string(raw[field]) for field in HEADERS["complaints"]
                            }
                            if any(not value for value in cleaned.values()):
                                continue
                            if any(
                                "\x00" in value or len(value) > (32767 if field == "text" else 255)
                                for field, value in cleaned.items()
                                if field != "complaint_time"
                            ):
                                continue
                            for field in ("store_id", "product_id"):
                                cleaned[field] = normalize_identifier(
                                    raw[field], field, participant=participant
                                )
                            complaint_time = _date(raw["complaint_time"], zone)
                        except (TypeError, ValueError, OverflowError):
                            continue
                        if period is not None and not period.contains(complaint_time, zone):
                            continue
                        payload = json.dumps(
                            [
                                cleaned["store_id"],
                                cleaned["product_id"],
                                complaint_time.isoformat(),
                                cleaned["text"],
                            ],
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        previous = db.execute(
                            "SELECT payload, part_id, row_number FROM seen WHERE case_id=?",
                            (cleaned["case_id"],),
                        ).fetchone()
                        if previous is None:
                            db.execute(
                                "INSERT INTO seen VALUES (?, ?, ?, ?)",
                                (cleaned["case_id"], payload, item["part_id"], number),
                            )
                            continue
                        old_payload, first_part, first_number = previous
                        code = "duplicate" if old_payload == payload else "conflict"
                        if needed_parts is None or item["part_id"] in needed_parts:
                            marks[item["part_id"]][number] = code
                        if code == "conflict" and (
                            needed_parts is None or first_part in needed_parts
                        ):
                            marks[first_part][first_number] = "conflict"
                db.commit()
        finally:
            db.close()
    return marks


def _part_files(by_part: dict[str, dict[str, dict]], root: Path, part: str) -> dict[str, Path]:
    return {kind: root / item["path"] for kind, item in by_part.get(part, {}).items()}


def _check_partition(dataset, part: str, manifest: dict) -> None:
    if part == AUDIT_PART:
        return
    scheme = manifest.get("partition_scheme")
    if scheme == "range-v1":
        size = int(manifest.get("part_size") or 0)
        if size <= 0:
            raise ManifestError("Для partition_scheme=range-v1 нужен положительный part_size")
        pairs = {
            (row.store_id, row.product_id)
            for row in (*dataset.labels, *dataset.cash_prices, *dataset.complaints)
        }
        pairs.update(dataset.blocked_positions)
        pairs.update(dataset.price_blocks)
        for store_id, product_id in pairs:
            if product_id == "45002":
                product_index = 0
            elif product_id.startswith("P") and product_id[1:].isdigit():
                product_index = int(product_id[1:])
            else:
                raise ManifestError(f"Неизвестный product_id для range-v1: {product_id}")
            expected = f"R{product_index // size:08d}"
            if expected != part:
                raise ManifestError(
                    f"Пара {store_id}/{product_id} лежит в части {part}, ожидалась {expected}"
                )
        return
    buckets = manifest.get("buckets")
    if not buckets:
        return
    for row in (*dataset.labels, *dataset.cash_prices, *dataset.complaints):
        expected = part_key(row.store_id, row.product_id, int(buckets))
        if expected != part:
            raise ManifestError(
                f"Пара {row.store_id}/{row.product_id} лежит в части {part}, ожидалась {expected}"
            )


def _implicit_manifest_cutoff(
    manifest: dict,
    root: Path,
    by_part: dict[str, dict[str, dict]],
    parts: list[str],
    *,
    as_of: datetime | None = None,
    period: ObservationPeriod | None = None,
    participant: bool = False,
) -> tuple[datetime, dict[str, dict[int, str]]]:
    """Resolve the cutoff and validate an unbounded cross-part observation span."""
    # A single part can deduplicate in the ordinary parser and retain identical diagnostics.
    marks = (
        complaint_marks(manifest, root, period=period, participant=participant)
        if len(parts) > 1
        else {}
    )
    latest: datetime | None = None
    first_day = last_day = None
    timezone = manifest.get("timezone") or "Europe/Moscow"
    zone = ZoneInfo(timezone)
    for part in parts:
        dataset = parse_part_files(
            _part_files(by_part, root, part),
            timezone,
            part_id=part,
            complaint_marks=marks.get(part) or None,
            period=period,
            participant=participant,
        )
        _check_partition(dataset, part, manifest)
        validate_observations(dataset, timezone, as_of=as_of, period=period)
        if period is None:
            part_first, part_last = observation_bounds(dataset, zone)
            if part_first is not None:
                first_day = part_first if first_day is None else min(first_day, part_first)
                last_day = part_last if last_day is None else max(last_day, part_last)
                if (last_day - first_day).days >= MAX_UNBOUNDED_DAYS:
                    raise ManifestError(
                        "Наблюдения охватывают более 366 календарных дней. "
                        "Укажите начало и конец периода наблюдения."
                    )
        observed = _last_observation(dataset, _price_block_times(dataset))
        latest = observed if latest is None or observed > latest else latest
    if period is not None and as_of is None:
        latest = period.cutoff(zone)
    elif as_of is not None:
        latest = as_of.astimezone(UTC)
    return latest or datetime(1970, 1, 1, tzinfo=UTC), marks


def test_database_url() -> str:
    url = database_url()
    head, _name = url.rsplit("/", 1)
    return head + "/price_control_test"


async def import_manifest(manifest_path: Path, *, database: str | None = None) -> str:
    manifest, root = load_manifest(manifest_path)
    by_part = verify_files(manifest, root)
    all_parts = group_parts(manifest)
    timezone = manifest.get("timezone") or "Europe/Moscow"
    period = _manifest_period(manifest, by_part)
    participant = _is_participant_manifest(by_part)
    delay = _manifest_print_delay(manifest)
    as_of_text = manifest.get("as_of") or ""
    requested_cutoff = datetime.fromisoformat(as_of_text) if as_of_text else None
    if requested_cutoff is not None and requested_cutoff.utcoffset() is None:
        raise ManifestError("as_of в манифесте должен содержать смещение часового пояса")
    try:
        validate_observations(Dataset(), timezone, as_of=requested_cutoff, period=period)
    except ValueError as exc:
        raise ManifestError(str(exc)) from exc
    # Fingerprint the requested snapshot. For an implicit cutoff, reuse the
    # first attempt's persisted Batch.as_of so identical manifests stay
    # idempotent and interrupted imports resume at exactly the same instant.
    key = fingerprint_manifest(manifest, timezone, as_of_text, delay, period)
    engine = Database(database or test_database_url())
    try:
        existing_job = None
        async with engine.sessions() as session:
            existing = await session.scalar(
                select(Batch).where(Batch.fingerprint == key, Batch.published.is_(True))
            )
            if existing is not None:
                return str(existing.id)
            existing_job = await session.scalar(
                select(ManifestJob).where(ManifestJob.fingerprint == key)
            )
            persisted_cutoff = None
            if existing_job is not None and existing_job.batch_id is not None:
                existing_batch = await session.get(Batch, existing_job.batch_id)
                persisted_cutoff = existing_batch.as_of if existing_batch is not None else None
        precomputed_marks = None
        needs_prepass = period is None and (
            (requested_cutoff is None and persisted_cutoff is None)
            or (requested_cutoff is not None and len(all_parts) > 1)
        )
        if needs_prepass:
            effective_cutoff, precomputed_marks = _implicit_manifest_cutoff(
                manifest,
                root,
                by_part,
                all_parts,
                as_of=requested_cutoff,
                period=period,
                participant=participant,
            )
        elif period is not None and requested_cutoff is None and persisted_cutoff is None:
            effective_cutoff = period.cutoff(ZoneInfo(timezone))
        else:
            effective_cutoff = _cutoff_for_attempt(requested_cutoff, persisted_cutoff)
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
                    as_of=effective_cutoff,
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
                    manifest={
                        "path": str(manifest_path),
                        "part_metrics": {},
                        "observation_period": period.payload() if period is not None else None,
                    },
                    created_at=now,
                    updated_at=now,
                )
                session.add(job)
                await session.flush()
                for part in all_parts:
                    session.add(ManifestPart(job_id=job.id, part_key=part, status="pending"))
            batch_id = job.batch_id
            job_id = job.id
            batch = await session.get(Batch, batch_id)
            if batch is None:
                raise ManifestError("Задание манифеста ссылается на отсутствующую загрузку")
            effective_cutoff = _cutoff_for_attempt(requested_cutoff, batch.as_of)
            completed_parts = set(
                await session.scalars(
                    select(ManifestPart.part_key).where(
                        ManifestPart.job_id == job_id, ManifestPart.status == "done"
                    )
                )
            )
            await session.commit()
        pending_parts = set(all_parts) - completed_parts
        marks = (
            precomputed_marks
            if precomputed_marks is not None
            else complaint_marks(
                manifest, root, needed_parts=pending_parts, period=period, participant=participant
            )
            if pending_parts and len(all_parts) > 1
            else {}
        )
        for part in sorted(pending_parts):
            await _import_part(
                engine,
                job_id=job_id,
                batch_id=batch_id,
                manifest=manifest,
                by_part=by_part,
                root=root,
                part=part,
                timezone=timezone,
                delay=delay,
                cutoff=effective_cutoff,
                marks=marks.get(part, {}),
                period=period,
                participant=participant,
            )
        await _publish(engine, batch_id, job_id)
        return str(batch_id)
    finally:
        await engine.close()


async def _import_part(engine: Database, **kwargs) -> None:
    async with engine.sessions() as session:
        part_row = await session.scalar(
            select(ManifestPart)
            .where(
                ManifestPart.job_id == kwargs["job_id"],
                ManifestPart.part_key == kwargs["part"],
            )
            .with_for_update()
        )
        if part_row is None:
            raise ManifestError(f"Нет состояния части {kwargs['part']}")
        if part_row.status == "done":
            return
        batch = await session.get(Batch, kwargs["batch_id"])
        job = await session.get(ManifestJob, kwargs["job_id"])
        try:
            files = _part_files(kwargs["by_part"], kwargs["root"], kwargs["part"])
            dataset = parse_part_files(
                files,
                kwargs["timezone"],
                part_id=kwargs["part"],
                complaint_marks=kwargs["marks"] or None,
                period=kwargs["period"],
                participant=kwargs["participant"],
            )
            _check_partition(dataset, kwargs["part"], kwargs["manifest"])
            try:
                validate_observations(
                    dataset,
                    kwargs["timezone"],
                    as_of=kwargs["cutoff"],
                    period=kwargs["period"],
                )
            except ValueError as exc:
                raise ManifestError(str(exc)) from exc
            result = analyze(dataset, as_of=kwargs["cutoff"], print_delay_minutes=kwargs["delay"])
            await write_part(
                session,
                batch,
                dataset,
                result,
                batch.uploaded_at,
                disjoint_pairs=kwargs["manifest"].get("partition_scheme") == "range-v1",
                continuous_calendar=len(kwargs["by_part"]) > 1,
            )
            part_row.counts = {
                **{kind: len(getattr(dataset, kind)) for kind in HEADERS},
                "import_issues": len(dataset.issues),
                "blocked_positions": len(dataset.blocked_positions),
                "checks": len(result.findings),
            }
            part_row.metrics = batch_statistics(dataset, result)
            job.updated_at = datetime.now(UTC)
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


async def _publish(engine: Database, batch_id, job_id) -> None:
    async with engine.sessions() as session:
        batch = await session.get(Batch, batch_id)
        job = await session.get(ManifestJob, job_id)
        parts = await session.stream(
            select(
                ManifestPart.part_key,
                ManifestPart.counts,
                ManifestPart.metrics,
            ).where(ManifestPart.job_id == job_id, ManifestPart.status == "done")
        )
        count_names = (*HEADERS, "import_issues", "blocked_positions", "checks")
        counts = {name: 0 for name in count_names}
        merged: dict[str, dict[str, int]] = {}
        legacy_metrics = (job.manifest or {}).get("part_metrics", {})
        legacy_counts = False
        part_count = 0
        async for part_key, stored_counts, stored_metrics in parts:
            part_count += 1
            part_counts = stored_counts
            if part_counts is None:
                # Compatibility for same-revision jobs completed by the earlier
                # importer, before per-part statistics had dedicated columns.
                part_counts = {}
                legacy_counts = True
            for name in count_names:
                counts[name] += int(part_counts.get(name, 0))
            stats = stored_metrics
            if stats is None:
                stats = legacy_metrics.get(part_key, {})
            for store, values in stats.items():
                slot = merged.setdefault(
                    store, {"complaints": 0, "promo_positions": 0, "promo_mismatches": 0}
                )
                for name in slot:
                    slot[name] += int(values.get(name, 0))
        if legacy_counts:
            for kind in (*HEADERS,):
                counts[kind] = int(
                    await session.scalar(
                        select(func.count())
                        .select_from(SourceRow)
                        .where(SourceRow.batch_id == batch_id, SourceRow.kind == kind)
                    )
                    or 0
                )
            counts["import_issues"] = int(
                await session.scalar(
                    select(func.count())
                    .select_from(ImportIssue)
                    .where(ImportIssue.batch_id == batch_id)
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
        counts["parts"] = part_count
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
                text("CREATE TEMP TABLE insert_probe (n integer, note text) ON COMMIT DROP")
            )
            chunk_started = time.perf_counter()
            for offset in range(0, rows, 500):
                await session.execute(
                    text("INSERT INTO insert_probe (n, note) VALUES (:n, :note)"),
                    [
                        {"n": index, "note": "batch"}
                        for index in range(offset, min(offset + 500, rows))
                    ],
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
