"""One small reference takes the same rows, issues and episodes on both import paths."""

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from price_control.analysis import analyze
from price_control.batch_import import (
    _check_partition,
    _cutoff_for_attempt,
    _implicit_manifest_cutoff,
    _manifest_print_delay,
    complaint_marks,
    fingerprint_manifest,
    import_manifest,
    verify_files,
)
from price_control.inputs import HEADERS, CashRow, Dataset, LabelRow, parse_sources
from price_control.storage import Batch, Check, Database, ImportIssue, ManifestJob, SourceRow

ROOT = Path(__file__).parent / "fixtures" / "case_min"


def _signature(store, product, reasons, risk, label, cash):
    return (
        store,
        product,
        tuple(reasons),
        risk,
        None if label is None else format(label, "f"),
        None if cash is None else format(cash, "f"),
    )


@pytest.mark.integration
async def test_batch_import_matches_the_direct_parser(
    tmp_path: Path, manifest_test_database_url: str
):
    files = []
    sources = {}
    for kind in HEADERS:
        payload = (ROOT / f"{kind}.csv").read_bytes()
        relative = Path(kind) / "case.csv"
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        with target.open(encoding="utf-8", newline="") as handle:
            rows = max(sum(1 for _line in handle) - 1, 0)
        files.append(
            {
                "path": relative.as_posix(),
                "kind": kind,
                "part_id": "case",
                "rows": rows,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
        sources[kind] = (f"{kind}.csv", payload)
    manifest = {
        "profile": "case",
        "profile_version": 1,
        "timezone": "Europe/Moscow",
        "print_delay_minutes": 0,
        "files": files,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    dataset = parse_sources(sources, "Europe/Moscow")
    analysed = analyze(dataset, print_delay_minutes=0)
    batch_id = await import_manifest(manifest_path, database=manifest_test_database_url)
    engine = Database(manifest_test_database_url)
    try:
        async with engine.sessions() as session:
            batch = await session.get(Batch, batch_id)
            stored_rows = list(
                await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id))
            )
            issues = list(
                await session.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id))
            )
            checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
        by_kind = {}
        for kind in HEADERS:
            by_kind[kind] = sum(row.kind == kind for row in stored_rows)
        assert by_kind == {kind: len(getattr(dataset, kind)) for kind in HEADERS}
        stored_issues = sorted(
            (issue.source, issue.code, issue.row_number, issue.field) for issue in issues
        )
        direct_issues = sorted(
            (issue.source, issue.code, issue.row_number, issue.field) for issue in dataset.issues
        )
        assert stored_issues == direct_issues
        assert sorted(
            _signature(
                check.store_id,
                check.product_id,
                check.reason_codes,
                check.risk,
                check.label_price,
                check.cash_price,
            )
            for check in checks
        ) == sorted(
            _signature(
                finding.store_id,
                finding.product_id,
                finding.reason_codes,
                finding.risk,
                finding.label_price,
                finding.cash_price,
            )
            for finding in analysed.findings
        )
        assert batch.published is True
        again = await import_manifest(manifest_path, database=manifest_test_database_url)
        assert again == batch_id
    finally:
        async with engine.sessions() as session:
            job = await session.scalar(select(ManifestJob).where(ManifestJob.batch_id == batch_id))
            if job is not None:
                await session.execute(delete(ManifestJob).where(ManifestJob.id == job.id))
            await session.execute(delete(Batch).where(Batch.id == batch_id))
            await session.commit()
        await engine.close()


def _write_complaint_manifest(
    tmp_path: Path,
    rows_by_part: dict[str, list[str]],
    *,
    timezone="Europe/Moscow",
):
    files = []
    for part, rows in rows_by_part.items():
        path = tmp_path / f"{part}.csv"
        payload = (",".join(HEADERS["complaints"]) + "\n" + "\n".join(rows) + "\n").encode("utf-8")
        path.write_bytes(payload)
        files.append({"kind": "complaints", "part_id": part, "path": path.name})
    return {"timezone": timezone, "files": files}


def test_cross_part_complaint_dedup_uses_normalized_timestamp_payload(tmp_path: Path):
    manifest = _write_complaint_manifest(
        tmp_path,
        {
            "a": ["C1,S1,P1,2026-04-01T10:00:00Z,Text"],
            "b": ["C1,S1,P1,2026-04-01T13:00:00+03:00,Text"],
        },
    )
    marks = complaint_marks(manifest, tmp_path)
    assert marks == {"b": {2: "duplicate"}}


def test_cross_part_complaint_conflict_marks_all_versions_only(tmp_path: Path):
    manifest = _write_complaint_manifest(
        tmp_path,
        {
            "a": ["C1,S1,P1,2026-04-01T10:00:00Z,First"],
            "b": ["C1,S1,P1,2026-04-01T13:00:00+03:00,Second"],
        },
    )
    marks = complaint_marks(manifest, tmp_path)
    assert marks == {"a": {2: "conflict"}, "b": {2: "conflict"}}


def test_zero_delay_is_not_replaced_by_default_and_same_cutoff_is_used():
    manifest = {"as_of": "", "print_delay_minutes": 0}
    delay = _manifest_print_delay(manifest)
    assert delay == 0
    cutoff = datetime.fromisoformat("2026-04-01T10:00:00+03:00").astimezone(UTC)
    sources = {
        "labels": (
            "labels.csv",
            (
                b"store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                b"S,P,10.00,regular,2026-04-01T10:00:00+03:00,,desk\n"
            ),
        ),
        "cash_prices": (
            "cash.csv",
            (
                b"store_id,product_id,cash_price,active_from,source_price_list\n"
                b"S,P,10.00,2026-04-01T10:00:00+03:00,PL\n"
            ),
        ),
        "complaints": ("complaints.csv", b"case_id,store_id,product_id,complaint_time,text\n"),
    }
    result = analyze(parse_sources(sources), as_of=cutoff, print_delay_minutes=delay)
    assert result.as_of == cutoff
    assert result.findings
    assert "print_pending" in result.findings[0].reason_codes


def test_manifest_fingerprint_changes_with_resolved_cutoff():
    manifest = {"profile_version": 1, "files": []}
    before = fingerprint_manifest(manifest, "Europe/Moscow", "2026-04-01T07:00:00+00:00", 0)
    after = fingerprint_manifest(manifest, "Europe/Moscow", "2026-04-01T07:00:01+00:00", 0)
    assert before != after


def test_implicit_cutoff_is_persisted_and_reused_on_resume():
    from datetime import UTC

    first = datetime(2026, 4, 1, 7, tzinfo=UTC)
    later = datetime(2026, 4, 1, 8, tzinfo=UTC)
    selected = _cutoff_for_attempt(None, now=first)
    resumed = _cutoff_for_attempt(None, selected, now=later)
    assert resumed == selected == first
    requested = datetime.fromisoformat("2026-04-01T10:00:00+03:00")
    assert _cutoff_for_attempt(requested, later) == first


def test_explicit_cutoff_fingerprint_is_offset_independent():
    manifest = {"profile_version": 1, "files": []}
    utc = fingerprint_manifest(manifest, "Europe/Moscow", "2026-04-01T07:00:00+00:00", 0)
    moscow = fingerprint_manifest(manifest, "Europe/Moscow", "2026-04-01T10:00:00+03:00", 0)
    assert utc == moscow


def test_range_partition_keeps_control_product_and_events_together():
    moment = datetime(2026, 4, 1, 7, tzinfo=UTC)
    dataset = Dataset(
        labels=[LabelRow("103", "45002", Decimal("119.99"), "regular", moment, None, "fixture", 2)],
        cash_prices=[CashRow("103", "45002", Decimal("139.99"), moment, "PL", 2)],
    )
    _check_partition(dataset, "R00000000", {"partition_scheme": "range-v1", "part_size": 4000})
    with pytest.raises(ValueError):
        _check_partition(dataset, "R00000001", {"partition_scheme": "range-v1", "part_size": 4000})


def test_range_partition_checks_known_pair_from_invalid_source_row():
    data = parse_sources(
        {
            "labels": (
                "labels.csv",
                (
                    b"store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                    b"S1,P00004000,bad,regular,2026-04-01T08:00:00Z,,desk\n"
                ),
            ),
            "cash_prices": (
                "cash.csv",
                b"store_id,product_id,cash_price,active_from,source_price_list\n",
            ),
            "complaints": (
                "complaints.csv",
                b"case_id,store_id,product_id,complaint_time,text\n",
            ),
        }
    )
    assert data.blocked_positions == {("S1", "P00004000")}
    with pytest.raises(ValueError):
        _check_partition(data, "R00000000", {"partition_scheme": "range-v1", "part_size": 4000})


def test_implicit_manifest_cutoff_matches_ordinary_analysis(tmp_path: Path):
    part_sources = {
        "R00000000": {
            "labels": (
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                "S1,P000000001,10.00,regular,2026-04-01T08:00:00Z,2026-04-01T14:00:00Z,desk\n"
            ),
            "cash_prices": (
                "store_id,product_id,cash_price,active_from,source_price_list\n"
                "S1,P000000001,10.00,2026-04-01T09:00:00Z,PL\n"
            ),
            "complaints": "case_id,store_id,product_id,complaint_time,text\n",
        },
        "R00000001": {
            "labels": (
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                "S2,P000004001,12.00,regular,2026-04-01T10:00:00Z,,desk\n"
            ),
            "cash_prices": (
                "store_id,product_id,cash_price,active_from,source_price_list\n"
                "S2,P000004001,12.00,2026-04-01T11:00:00Z,PL\n"
            ),
            "complaints": (
                "case_id,store_id,product_id,complaint_time,text\n"
                "C1,S2,P000004001,2026-04-01T15:00:00Z,latest\n"
            ),
        },
    }
    files = []
    direct_parts = []
    for part, sources in part_sources.items():
        direct_parts.append(sources)
        for kind, text in sources.items():
            path = tmp_path / part / f"{kind}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = text.encode("utf-8")
            path.write_bytes(payload)
            files.append(
                {
                    "kind": kind,
                    "part_id": part,
                    "path": path.relative_to(tmp_path).as_posix(),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "bytes": len(payload),
                    "rows": max(len(text.splitlines()) - 1, 0),
                }
            )
    manifest = {
        "timezone": "Europe/Moscow",
        "partition_scheme": "range-v1",
        "part_size": 4000,
        "files": files,
    }
    by_part = verify_files(manifest, tmp_path)
    cutoff, _marks = _implicit_manifest_cutoff(manifest, tmp_path, by_part, sorted(part_sources))
    direct_sources = {}
    for kind in HEADERS:
        header = direct_parts[0][kind].splitlines()[0]
        rows = [source[kind].splitlines()[1:] for source in direct_parts]
        direct_sources[kind] = (
            f"{kind}.csv",
            (
                header + "\n" + "\n".join(line for part_rows in rows for line in part_rows) + "\n"
            ).encode(),
        )
    ordinary = analyze(parse_sources(direct_sources))
    assert cutoff == ordinary.as_of
