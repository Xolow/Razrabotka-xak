import argparse
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("auth", "student", "event", "import", "analytics")


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--check", action="store_true")
    check = arguments.parse_args().check
    sys.path[:0] = [
        str(ROOT / "common"),
        *(str(ROOT / "services" / f"{s}-service") for s in SERVICES),
    ]
    drift = []
    for name in SERVICES:
        app = importlib.import_module(f"{name}_service.main").app
        result = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
        output = ROOT / "contracts" / "openapi" / f"{name}.json"
        if not check:
            output.write_text(result)
        elif not output.exists() or output.read_text() != result:
            drift.append(name)
    if drift:
        raise SystemExit("OpenAPI contracts changed: " + ", ".join(drift))


if __name__ == "__main__":
    main()
