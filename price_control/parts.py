"""Stable part ids for a manifest import.

A store–product pair, including its whole month of events, stays in one part.
"""

from __future__ import annotations

from hashlib import sha256

AUDIT_PART = "audit"


def bucket_of(product_id: str, buckets: int) -> int:
    if buckets < 1:
        raise ValueError("buckets must be positive")
    digest = sha256(product_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % buckets


def part_key(store_id: str, product_id: str, buckets: int) -> str:
    bucket = bucket_of(product_id, buckets)
    return f"{store_id}-b{bucket:02d}"
