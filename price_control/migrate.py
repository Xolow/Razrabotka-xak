"""Apply Alembic revisions. Existing databases are adopted only after a schema check."""

from __future__ import annotations

import sys
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command

from .schema_audit import inspect_sync
from .settings import sync_database_url


def project_root() -> Path:
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "alembic.ini").exists():
            return candidate
    return Path.cwd()


def configuration() -> Config:
    root = project_root()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.set_main_option("sqlalchemy.url", sync_database_url().replace("%", "%%"))
    return config


def upgrade() -> None:
    command.upgrade(configuration(), "head")


def accept_baseline() -> None:
    config = configuration()
    engine = create_engine(sync_database_url(), pool_pre_ping=True)
    with engine.connect() as connection:
        names = set(inspect(connection).get_table_names())
        if "alembic_version" in names or "price_batches" not in names:
            fresh = "price_batches" not in names
        else:
            problems = inspect_sync(connection)
            if problems:
                print("Схема не совпадает с baseline. Данные не изменялись.")
                for item in problems:
                    print(f"- {item}")
                raise SystemExit(2)
            fresh = False
    if fresh or "alembic_version" in names:
        command.upgrade(config, "head")
        return
    command.stamp(config, "0001_baseline")
    command.upgrade(config, "head")


def main() -> None:
    if "--accept-baseline" in sys.argv:
        accept_baseline()
    else:
        upgrade()


if __name__ == "__main__":
    main()
