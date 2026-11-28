import os
from pathlib import Path
from secrets import token_hex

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

path = Path(".env")
try:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write("\n".join(lines) + "\n")
except FileExistsError:
    print(".env уже существует")
else:
    print("Создан .env; учётная запись организатора указана в DEMO_USERNAME и DEMO_PASSWORD.")
