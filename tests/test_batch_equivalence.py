"""One small reference takes the same rows, issues and episodes on both import paths."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, select

from price_control.analysis import analyze
from price_control.batch_import import import_manifest
from price_control.inputs import HEADERS, parse_sources
from price_control.storage import Batch, Check, Database, ImportIssue, ManifestJob, SourceRow

ROOT = Path(__file__).parent / "fixtures" / "case_min"
AS_OF = "2026-04-02T10:00:00+03:00"
TEST_URL = "postgresql+asyncpg://price:price_control_local@127.0.0.1:5432/price_control_test"


def _signature(store, product, reasons, risk, label, cash):
    return (
        store,
        product,
        tuple(reasons),
        risk,
        None if label is None else format(label, "f"),
        None if cash is None else format(cash, "f"),
    )


async def test_batch_import_matches_the_direct_parser(tmp_path: Path):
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
        "as_of": AS_OF,
        "print_delay_minutes": 120,
        "files": files,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    dataset = parse_sources(sources, "Europe/Moscow")
    analysed = analyze(
        dataset,
        as_of=datetime.fromisoformat(AS_OF),
        print_delay_minutes=120,
    )
    batch_id = await import_manifest(manifest_path, database=TEST_URL)
    engine = Database(TEST_URL)
    try:
        async with engine.sessions() as session:
            batch = await session.get(Batch, batch_id)
            stored_rows = list(
                await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id))
            )
            issues = list(
                await session.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id))
            )
            checks = list(
                await session.scalars(select(Check).where(Check.batch_id == batch.id))
            )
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
        again = await import_manifest(manifest_path, database=TEST_URL)
        assert again == batch_id
    finally:
        async with engine.sessions() as session:
            job = await session.scalar(select(ManifestJob).where(ManifestJob.batch_id == batch_id))
            if job is not None:
                await session.execute(delete(ManifestJob).where(ManifestJob.id == job.id))
            await session.execute(delete(Batch).where(Batch.id == batch_id))
            await session.commit()
        await engine.close()
