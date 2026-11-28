import os
from argparse import ArgumentParser
from pathlib import Path
from secrets import token_hex

parser = ArgumentParser(description="Создать локальный файл настроек с новыми паролями")
parser.add_argument("--output", type=Path, default=Path(".env"))
args = parser.parse_args()

example = Path(".env.example")
values = {
    name: token_hex(length)
    for name, length in {
        "POSTGRES_PASSWORD": 24,
        "AUTH_DB_PASSWORD": 24,
        "STUDENT_DB_PASSWORD": 24,
        "EVENT_DB_PASSWORD": 24,
        "IMPORT_DB_PASSWORD": 24,
        "ANALYTICS_DB_PASSWORD": 24,
        "RABBITMQ_PASSWORD": 24,
        "AUTH_SECRET": 32,
        "INTERNAL_TOKEN": 32,
        "DEMO_PASSWORD": 12,
        "GRAFANA_ADMIN_PASSWORD": 16,
    }.items()
}

lines = []
for line in example.read_text().splitlines():
    key = line.partition("=")[0]
    lines.append(f"{key}={values[key]}" if key in values else line)

path = args.output
try:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write("\n".join(lines) + "\n")
except FileExistsError:
    print(f"{path} уже существует")
else:
    print(f"Создан {path}. Учётная запись организатора указана в DEMO_USERNAME и DEMO_PASSWORD.")
