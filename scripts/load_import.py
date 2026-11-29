"""Post unique synthetic imports and print completion times. Does not reuse fingerprints."""

from __future__ import annotations

import argparse
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx


def files(token: str) -> dict:
    return {
        "labels": (
            "labels.csv",
            (
                "store_id,product_id,price_label,label_type,changed_at,printed_at,source\n"
                f"{token},P1,10.00,regular,2026-04-01T08:00:00+03:00,2026-04-01T08:10:00+03:00,load\n"
            ).encode(),
        ),
        "cash_prices": (
            "cash_prices.csv",
            (
                "store_id,product_id,cash_price,active_from,source_price_list\n"
                f"{token},P1,12.00,2026-04-01T08:00:00+03:00,PL\n"
            ).encode(),
        ),
        "complaints": (
            "complaints.csv",
            b"case_id,store_id,product_id,complaint_time,text\n",
        ),
    }


def one(client: httpx.Client, index: int) -> float:
    started = time.perf_counter()
    created = client.post("/api/v1/import-jobs", files=files(f"L{index}-{uuid.uuid4().hex[:8]}"))
    created.raise_for_status()
    job_id = created.json()["job_id"]
    while True:
        body = client.get(f"/api/v1/import-jobs/{job_id}").json()
        if body["status"] in {"succeeded", "failed"}:
            if body["status"] != "succeeded":
                raise RuntimeError(body)
            return time.perf_counter() - started
        time.sleep(0.2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        client.get("/health/ready").raise_for_status()
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            durations = list(pool.map(lambda index: one(client, index), range(args.count)))
    elapsed = time.perf_counter() - started
    ordered = sorted(durations)
    print(f"jobs={args.count} concurrency={args.concurrency} elapsed={elapsed:.2f}s")
    print(f"median={ordered[len(ordered)//2]:.2f}s max={ordered[-1]:.2f}s")


if __name__ == "__main__":
    main()
