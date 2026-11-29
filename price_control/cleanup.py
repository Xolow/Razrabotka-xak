"""Remove expired technical files. Business rows, checks and history stay in PostgreSQL."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from .files import Storage
from .settings import artifact_ttl_hours, database_url, staging_ttl_hours, storage_root
from .storage import Database, ImportJob

logger = logging.getLogger(__name__)
AREAS = ("raw", "staging", "normalized", "results")


async def cleanup(storage: Storage, database: Database) -> int:
    now = datetime.now(UTC)
    artifact_cutoff = now - timedelta(hours=artifact_ttl_hours())
    staging_cutoff = now - timedelta(hours=staging_ttl_hours())
    removed = 0
    async with database.sessions() as session:
        jobs = (await session.execute(select(ImportJob.id, ImportJob.status, ImportJob.updated_at))).all()
    known = {str(job.id) for job in jobs}
    expired = {
        str(job.id)
        for job in jobs
        if job.status in {"succeeded", "failed"} and job.updated_at <= artifact_cutoff
    }
    for job_id in expired:
        for area in ("raw", "normalized", "results"):
            removed += _remove(storage, f"{area}/{job_id}")
    for area in AREAS:
        folder = storage.root / area
        if not folder.is_dir():
            continue
        limit = staging_cutoff if area == "staging" else artifact_cutoff
        for child in folder.iterdir():
            if child.name in known or not _older_than(child, limit):
                continue
            removed += _remove(storage, f"{area}/{child.name}")
    temporary = storage.root / "tmp"
    if temporary.is_dir():
        for path in temporary.rglob("*"):
            if path.is_file() and _older_than(path, staging_cutoff):
                path.unlink(missing_ok=True)
                removed += 1
    return removed


def _older_than(path, cutoff: datetime) -> bool:
    modified = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    return modified <= cutoff


def _remove(storage: Storage, key: str) -> int:
    try:
        storage.delete_tree(key)
        return 1
    except (OSError, ValueError):
        logger.info("skip cleanup key=%s", key.split("/")[0])
        return 0


async def _main() -> None:
    logging.basicConfig(level=os.getenv("PRICING_LOG_LEVEL", "INFO"))
    database = Database(database_url())
    try:
        removed = await cleanup(Storage(storage_root()), database)
    finally:
        await database.close()
    logger.info("cleanup removed %s paths", removed)


def main() -> None:
    import asyncio

    asyncio.run(_main())


if __name__ == "__main__":
    main()
