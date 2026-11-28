import argparse
import os
import sys
import time
from pathlib import Path

import httpx

FILES = {"students": "Студенты", "events": "Мероприятия", "registrations": "Заявки"}


def locate(directory: Path, name: str) -> Path:
    for filename in (f"{name}.xlsx", f"{name} (1).xlsx", f"{name}(1).xlsx"):
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"В {directory} отсутствует {name}.xlsx")


def run(directory: Path, base_url: str, timeout: float) -> None:
    files = {kind: locate(directory, name) for kind, name in FILES.items()}
    with httpx.Client(base_url=base_url, timeout=30) as client:
        result = client.post(
            "/api/v1/auth/login",
            json={
                "username": os.getenv("DEMO_USERNAME", "organizer"),
                "password": os.environ["DEMO_PASSWORD"],
            },
        ).raise_for_status()
        client.headers["Authorization"] = f"Bearer {result.json()['access_token']}"
        for kind, path in files.items():
            with path.open("rb") as handle:
                job = (
                    client.post(
                        "/api/v1/imports",
                        data={"file_type": kind},
                        files={
                            "file": (
                                path.name,
                                handle,
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            )
                        },
                    )
                    .raise_for_status()
                    .json()
                )
            deadline = time.monotonic() + timeout
            while job["status"] in ("pending", "running") and time.monotonic() < deadline:
                time.sleep(0.5)
                job = client.get(f"/api/v1/imports/{job['id']}").raise_for_status().json()
            print(
                f"{path.name} — {job['status']}: обработано {job['processed_rows']}, "
                f"импортировано {job['imported_rows']}, уже есть {job['duplicate_rows']}, "
                f"отклонено {job['error_count']}. Импорт {job['id']}"
            )
            if job["status"] != "completed":
                raise RuntimeError("Импорт не завершён успешно. Проверьте состояние задачи.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Загрузить три исходные таблицы в StudentClub по порядку"
    )
    parser.add_argument("directory", type=Path, nargs="?", default=Path("data/source"))
    parser.add_argument("--base-url", default=os.getenv("BASE_URL", "http://localhost:8080"))
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    try:
        run(args.directory, args.base_url, args.timeout)
    except (OSError, KeyError, httpx.HTTPError, RuntimeError) as error:
        print(f"Импорт прерван. {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
