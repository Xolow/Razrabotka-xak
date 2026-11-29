"""Create import directories and the user/group split used by the analysis container."""

from __future__ import annotations

import os
from pathlib import Path

from .settings import storage_root

APP_UID = 10001
APP_GID = 10001
ANALYSIS_GID = 10002
ANALYSIS_UID = 10002


def prepare(root: Path | None = None) -> None:
    base = root or storage_root()
    base.mkdir(parents=True, exist_ok=True)
    layout = {
        "raw": (APP_UID, APP_GID, 0o700),
        "staging": (APP_UID, APP_GID, 0o700),
        "tmp": (APP_UID, APP_GID, 0o700),
        "normalized": (APP_UID, ANALYSIS_GID, 0o2750),
        "results": (ANALYSIS_UID, APP_GID, 0o2770),
    }
    for name, (uid, gid, mode) in layout.items():
        path = base / name
        path.mkdir(exist_ok=True)
        os.chown(path, uid, gid)
        os.chmod(path, mode)


def main() -> None:
    prepare()


if __name__ == "__main__":
    main()
