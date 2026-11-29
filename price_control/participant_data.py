"""Locate and read the original files supplied for participant-data tests."""

import os
from collections.abc import Mapping
from datetime import date
from hashlib import sha256
from pathlib import Path

from .observation import ObservationPeriod

PARTICIPANT_FILES = {
    "labels": "price_labels.csv",
    "cash_prices": "cash_prices.csv",
    "complaints": "complaints.csv",
}
PARTICIPANT_PERIOD = ObservationPeriod(date(2026, 4, 1), date(2026, 4, 21))
PARTICIPANT_HASHES = {
    "labels": "042f6f3f60228f5678533657e8c099d3cb7b5b2dcd2aebc07ab9a21ac28906ba",
    "cash_prices": "ab0233d3079f546c152c7422e8a3f12aef56871abacc31e9d252978b5d3b0efc",
    "complaints": "6228fe50e5f75338f3e7195e15cca6c386b2faf036dce2ad34e1e9361477dd30",
}


def participant_period_from_hashes(hashes: Mapping[str, str]) -> ObservationPeriod | None:
    """The supplied case uses a fixed observation window even if files are renamed."""
    return PARTICIPANT_PERIOD if hashes == PARTICIPANT_HASHES else None


def resolve_participant_period(
    requested: ObservationPeriod | None, known: ObservationPeriod | None
) -> ObservationPeriod | None:
    if requested is not None and known is not None and (
        requested.start < known.start or requested.end > known.end
    ):
        raise ValueError("Для выданного набора выберите период в пределах 1–21 апреля 2026 года.")
    return requested or known


def observation_period_for_sources(
    sources: Mapping[str, tuple[str, bytes]], requested: ObservationPeriod | None
) -> ObservationPeriod | None:
    return resolve_participant_period(requested, participant_period_for_sources(sources))


def participant_period_for_sources(
    sources: Mapping[str, tuple[str, bytes]],
) -> ObservationPeriod | None:
    hashes = {kind: sha256(payload).hexdigest() for kind, (_filename, payload) in sources.items()}
    return participant_period_from_hashes(hashes)


def participant_data_dir() -> Path:
    configured = os.getenv("PRICING_PARTICIPANT_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[1] / "data" / "participants"


def read_participant_sources(directory: Path) -> dict[str, tuple[str, bytes]]:
    return {
        kind: (name, (directory / name).read_bytes())
        for kind, name in PARTICIPANT_FILES.items()
    }
