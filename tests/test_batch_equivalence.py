"""One small reference takes the same rows, issues and episodes on both import paths."""

import csv
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select

from price_control.analysis import analyze
from price_control.batch_import import (
    ManifestError,
    _check_partition,
    _cutoff_for_attempt,
    _implicit_manifest_cutoff,
    _is_participant_manifest,
    _manifest_period,
    _manifest_print_delay,
    complaint_marks,
    fingerprint_manifest,
    import_manifest,
    verify_files,
)
from price_control.inputs import (
    HEADERS,
    CashRow,
    Dataset,
    LabelRow,
    parse_part_files,
    parse_sources,
)
from price_control.observation import ObservationPeriod
from price_control.participant_data import PARTICIPANT_HASHES, PARTICIPANT_PERIOD
from price_control.storage import Batch, Check, Database, ImportIssue, ManifestJob, SourceRow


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
    tmp_path: Path, manifest_test_database_url: str, pricing_sources
):
    filename, complaints = pricing_sources["complaints"]
    pricing_sources["complaints"] = (
        filename,
        complaints
        + b"C2,S1,P1,2026-01-06T19:00:00,first complaint\n"
        + b"C2,S1,P1,2026-01-06T19:00:00,different complaint\n",
    )
    files = []
    for kind, (_, payload) in pricing_sources.items():
        relative = Path(kind) / "case.csv"
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        with target.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            next(reader)
            rows = sum(1 for _record in reader)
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
    manifest = {
        "profile": "case",
        "profile_version": 1,
        "timezone": "Europe/Moscow",
        "observation_from": "2026-01-06",
        "observation_to": "2026-01-06",
        "print_delay_minutes": 0,
        "files": files,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    period = ObservationPeriod(date(2026, 1, 6), date(2026, 1, 6))
    cutoff = period.cutoff(ZoneInfo("Europe/Moscow"))
    dataset = parse_sources(pricing_sources, "Europe/Moscow", period=period)
    analysed = analyze(dataset, as_of=cutoff, print_delay_minutes=0)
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
        assert batch.as_of == cutoff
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


def test_invalid_complaint_identifier_does_not_poison_cross_part_dedup(tmp_path: Path):
    manifest = _write_complaint_manifest(
        tmp_path,
        {
            "a": ["C1,-1,P1,2026-04-01T10:00:00Z,Text"],
            "b": ["C1,S1,P1,2026-04-01T10:00:00Z,Text"],
            "c": ["C1,S1,P1,2026-04-01T10:00:00Z,Text"],
        },
    )
    assert complaint_marks(manifest, tmp_path) == {"c": {2: "duplicate"}}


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


def test_observation_period_is_part_of_manifest_fingerprint():
    manifest = {"profile_version": 1, "files": []}
    april = ObservationPeriod(date(2026, 4, 1), date(2026, 4, 21))
    may = ObservationPeriod(date(2026, 5, 1), date(2026, 5, 21))

    assert fingerprint_manifest(manifest, "Europe/Moscow", "", 120, april) != fingerprint_manifest(
        manifest, "Europe/Moscow", "", 120, may
    )


def test_manifest_period_is_auto_recognized_for_exact_single_part_and_bounded_for_case():
    by_part = {
        "only": {
            kind: {"sha256": digest}
            for kind, digest in PARTICIPANT_HASHES.items()
        }
    }

    assert _is_participant_manifest(by_part)
    assert not _is_participant_manifest({"other": {}})
    assert _manifest_period({}, by_part) == PARTICIPANT_PERIOD
    assert _manifest_period(
        {"observation_from": "2026-04-03", "observation_to": "2026-04-10"}, by_part
    ) == ObservationPeriod(date(2026, 4, 3), date(2026, 4, 10))
    with pytest.raises(ManifestError, match="пределах 1–21 апреля"):
        _manifest_period(
            {"observation_from": "2026-03-31", "observation_to": "2026-04-10"},
            by_part,
        )
    with pytest.raises(ManifestError, match="обе даты"):
        _manifest_period({"observation_from": "2026-04-01"}, {"other": {}})
    with pytest.raises(ManifestError, match="не позднее конца"):
        _manifest_period(
            {"observation_from": "2026-04-20", "observation_to": "2026-04-01"},
            {"other": {}},
        )


def test_period_filters_out_of_window_complaints_before_cross_part_dedup(tmp_path: Path):
    manifest = _write_complaint_manifest(
        tmp_path,
        {
            "a": ["C1,S1,P1,2026-03-31T20:00:00Z,Before period"],
            "b": ["C1,S1,P1,2026-04-01T02:00:00+03:00,Inside period"],
        },
    )
    period = PARTICIPANT_PERIOD

    marks = complaint_marks(manifest, tmp_path, period=period)
    inside = parse_part_files(
        {"complaints": tmp_path / "b.csv"},
        "Europe/Moscow",
        part_id="b",
        complaint_marks=marks.get("b"),
        period=period,
    )

    assert marks == {}
    assert [row.case_id for row in inside.complaints] == ["C1"]
    assert not any(issue.code in {"duplicate", "conflict"} for issue in inside.issues)


def test_direct_parser_period_filters_primary_times_and_print_marks():
    sources = {
        "labels": (
            "labels.csv",
            (
                b"store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                b"S1,P1,10,regular,2026-03-31T20:00:00Z,,desk\n"
                b"S1,P1,10,regular,2026-04-01T02:00:00+03:00,2026-04-22T00:00:00Z,desk\n"
            ),
        ),
        "cash_prices": (
            "cash.csv",
            (
                b"store_id,product_id,cash_price,active_from,source_price_list\n"
                b"S1,P1,11,2026-03-31T20:00:00Z,PL\n"
                b"S1,P1,11,2026-04-01T02:00:00+03:00,PL\n"
            ),
        ),
        "complaints": (
            "complaints.csv",
            (
                b"case_id,store_id,product_id,complaint_time,text\n"
                b"C1,S1,P1,2026-03-31T20:00:00Z,outside\n"
                b"C2,S1,P1,2026-04-01T02:00:00+03:00,inside\n"
            ),
        ),
    }

    dataset = parse_sources(sources, "Europe/Moscow", period=PARTICIPANT_PERIOD)

    assert len(dataset.labels) == len(dataset.cash_prices) == len(dataset.complaints) == 1
    assert dataset.labels[0].printed_at is None
    assert [issue.code for issue in dataset.issues] == [
        "outside_observation_period",
        "outside_observation_period",
        "outside_observation_period",
        "outside_observation_period",
    ]
    assert dataset.issues[1].field == "printed_at"


def test_unbounded_observation_span_is_checked_across_manifest_parts(tmp_path: Path):
    manifest = {"timezone": "Europe/Moscow", "files": []}
    by_part = {}
    for part, stamp in (
        ("old", "2024-01-01T08:00:00+03:00"),
        ("new", "2026-04-01T08:00:00+03:00"),
    ):
        by_part[part] = {}
        payloads = {
            "labels": (
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                f"S{part},P{part},10,regular,{stamp},,input\n"
            ),
            "cash_prices": "store_id,product_id,cash_price,active_from,source_price_list\n",
            "complaints": "case_id,store_id,product_id,complaint_time,text\n",
        }
        for kind, content in payloads.items():
            path = tmp_path / part / f"{kind}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            by_part[part][kind] = {"path": path.relative_to(tmp_path).as_posix()}
            manifest["files"].append(
                {"kind": kind, "part_id": part, "path": path.relative_to(tmp_path).as_posix()}
            )

    with pytest.raises(ManifestError, match="более 366 календарных дней"):
        _implicit_manifest_cutoff(manifest, tmp_path, by_part, sorted(by_part))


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


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_implicit_manifest_cutoff_matches_ordinary_analysis(tmp_path: Path, encoding: str):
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
            payload = text.encode(encoding)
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
