from datetime import timedelta
from pathlib import Path

from club.config import Settings

QUEUE = "studentclub.import"
DISPATCH_LEASE = timedelta(minutes=5)
DISPATCH_LIMIT = 20


class ImportSettings(Settings):
    import_dir: Path = Path("/var/lib/studentclub/imports")


settings = ImportSettings(service="import")
