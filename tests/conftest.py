import csv
import io
import os

import pytest

from price_control.inputs import HEADERS


@pytest.fixture
def pricing_sources():
    rows = {
        "labels": [
            ("S1", "P1", "49.50", "promo", "2026-01-06T10:00:00", "2026-01-07T10:00:00", "desk"),
            ("S2", "P1", "49.50", "regular", "2026-01-06T10:00:00", "2026-01-06T13:00:00", "desk"),
        ],
        "cash_prices": [
            ("S1", "P1", "55.75", "2026-01-06T10:00:00", "PL"),
            ("S1", "P1", "55.75", "2026-01-06T10:00:00", "PL"),
            ("S2", "P1", "49.50", "2026-01-06T10:00:00", "PL"),
            ("", "P1", "50.00", "2026-01-06T10:00:00", "PL"),
        ],
        "complaints": [
            ("C1", "S1", "P1", "2026-01-06T18:00:00", "Разные цены"),
        ],
    }
    sources = {}
    for kind, records in rows.items():
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(HEADERS[kind])
        writer.writerows(records)
        sources[kind] = (f"{kind}.csv", buffer.getvalue().encode())
    return sources


@pytest.fixture
def replay_sources():
    rows = {
        "labels": "103,45002,119.99,promo,2026-04-01 07:35,2026-04-02 10:00,promo",
        "cash_prices": "103,45002,139.99,2026-04-01 07:00,PL-1003",
        "complaints": "C-003,103,45002,2026-04-01 19:20,Цена на ценнике ниже",
    }
    return {
        kind: (f"{kind}.csv", f"{','.join(HEADERS[kind])}\n{row}\n".encode())
        for kind, row in rows.items()
    }


@pytest.fixture
def manifest_test_database_url():
    url = os.getenv("PRICING_MANIFEST_TEST_DATABASE_URL")
    if not url:
        pytest.skip("PRICING_MANIFEST_TEST_DATABASE_URL must point to dedicated PostgreSQL")
    return url
