"""Compare a live database with the legacy tables before Alembic adopts it."""

from __future__ import annotations

from sqlalchemy import inspect

from .storage import Base

LEGACY_TABLES = (
    "price_batches",
    "price_source_rows",
    "price_import_issues",
    "price_checks",
    "price_check_events",
)


def differences(inspector) -> list[str]:
    names = set(inspector.get_table_names())
    found = []
    for table_name in LEGACY_TABLES:
        if table_name not in names:
            found.append(f"нет таблицы {table_name}")
            continue
        expected = {column.name for column in Base.metadata.tables[table_name].columns}
        actual = {column["name"] for column in inspector.get_columns(table_name)}
        missing = expected - actual
        extra = actual - expected
        if missing:
            found.append(f"{table_name}: нет колонок {', '.join(sorted(missing))}")
        if extra:
            found.append(f"{table_name}: лишние колонки {', '.join(sorted(extra))}")
    if "price_batches" in names:
        unique = {
            column
            for constraint in inspector.get_unique_constraints("price_batches")
            for column in constraint.get("column_names") or []
        }
        indexes = {
            column
            for index in inspector.get_indexes("price_batches")
            if index.get("unique")
            for column in index.get("column_names") or []
        }
        if "fingerprint" not in unique | indexes:
            found.append("price_batches.fingerprint не уникален")
    return found


def inspect_sync(connection) -> list[str]:
    return differences(inspect(connection))
