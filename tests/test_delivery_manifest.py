import json
from datetime import date

import pytest
from sqlalchemy import func, select

from price_control import batch_import
from price_control.storage import Batch, Database, ManifestJob, ManifestPart
from scripts.profiles import write_large


@pytest.mark.integration
async def test_range_import_resumes_and_publishes_one_batch(
    tmp_path, monkeypatch, manifest_test_database_url
):
    write_large(
        tmp_path,
        seed=42,
        stores=3,
        products=4100,
        days=7,
        start=date(2026, 4, 1),
        daily_update_percent=1,
    )
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    key = batch_import.fingerprint_manifest(
        manifest, manifest["timezone"], manifest["as_of"], manifest["print_delay_minutes"]
    )
    import_part = batch_import._import_part

    async def interrupt_second(engine, **kwargs):
        if kwargs["part"] == "R00000001":
            raise RuntimeError("interrupted")
        await import_part(engine, **kwargs)

    monkeypatch.setattr(batch_import, "_import_part", interrupt_second)
    with pytest.raises(RuntimeError, match="interrupted"):
        await batch_import.import_manifest(path, database=manifest_test_database_url)

    engine = Database(manifest_test_database_url)
    try:
        async with engine.sessions() as session:
            job = await session.scalar(select(ManifestJob).where(ManifestJob.fingerprint == key))
            assert job is not None
            batch_id = job.batch_id
            incomplete = await session.get(Batch, batch_id)
            assert incomplete.published is False
            done = await session.scalar(
                select(func.count()).select_from(ManifestPart).where(
                    ManifestPart.job_id == job.id, ManifestPart.status == "done"
                )
            )
            assert done == 1

        monkeypatch.setattr(batch_import, "_import_part", import_part)
        resumed = await batch_import.import_manifest(path, database=manifest_test_database_url)
        assert resumed == str(batch_id)
        assert await batch_import.import_manifest(path, database=manifest_test_database_url) == resumed
        async with engine.sessions() as session:
            published = await session.get(Batch, batch_id)
            assert published.published is True
            assert published.counts["parts"] == 2
            assert published.counts["import_issues"] == 4
    finally:
        async with engine.sessions() as session:
            job = await session.scalar(select(ManifestJob).where(ManifestJob.fingerprint == key))
            if job is not None:
                batch = await session.get(Batch, job.batch_id)
                await session.delete(job)
                await session.flush()
                await session.delete(batch)
                await session.commit()
        await engine.close()
