"""Process configuration. Defaults are for a local Compose stack, not production secrets."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import URL


def timezone_name() -> str:
    return os.getenv("PRICING_TIMEZONE", "Europe/Moscow")


def database_url() -> str:
    configured = os.getenv("PRICING_DATABASE_URL")
    if configured:
        return configured
    url = URL.create(
        "postgresql+asyncpg",
        username=os.getenv("PRICING_DB_USER", "price"),
        password=os.getenv("PRICING_DB_PASSWORD", "price_control_local"),
        host=os.getenv("PRICING_DB_HOST", "127.0.0.1"),
        port=int(os.getenv("PRICING_DB_PORT", "5432")),
        database=os.getenv("PRICING_DB_NAME", "price_control"),
    )
    return url.render_as_string(hide_password=False)


def sync_database_url() -> str:
    return database_url().replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)


def storage_root() -> Path:
    return Path(os.getenv("PRICING_STORAGE_ROOT", "/var/lib/price-control"))


def rabbitmq_url() -> str:
    return os.getenv(
        "PRICING_RABBITMQ_URL",
        "amqp://price:price_control_local@rabbitmq:5672/",
    )


def analysis_target() -> str:
    return os.getenv("PRICING_ANALYSIS_TARGET", "analysis:50051")


def max_attempts() -> int:
    return _bounded_int("PRICING_JOB_MAX_ATTEMPTS", 3, minimum=1, maximum=20)


def lease_seconds() -> int:
    return _bounded_int("PRICING_LEASE_SECONDS", 120, minimum=5, maximum=3600)


def renew_seconds() -> int:
    return _bounded_int("PRICING_LEASE_RENEW_SECONDS", 30, minimum=1, maximum=600)


def grpc_deadline_seconds() -> int:
    return _bounded_int("PRICING_GRPC_DEADLINE_SECONDS", 60, minimum=1, maximum=600)


def retry_delay_seconds() -> int:
    return _bounded_int("PRICING_RETRY_DELAY_SECONDS", 10, minimum=0, maximum=3600)


def dispatch_interval_seconds() -> float:
    return min(30.0, max(0.2, float(os.getenv("PRICING_DISPATCH_INTERVAL_SECONDS", "1"))))


def publish_lease_seconds() -> int:
    return _bounded_int("PRICING_PUBLISH_LEASE_SECONDS", 20, minimum=2, maximum=300)


def visibility_seconds() -> int:
    return _bounded_int("PRICING_VISIBILITY_SECONDS", 30, minimum=5, maximum=3600)


def artifact_ttl_hours() -> int:
    return _bounded_int("PRICING_ARTIFACT_TTL_HOURS", 168, minimum=1, maximum=24 * 90)


def staging_ttl_hours() -> int:
    return _bounded_int("PRICING_STAGING_TTL_HOURS", 6, minimum=1, maximum=24 * 14)


def otel_enabled() -> bool:
    return os.getenv("PRICING_OTEL_ENABLED") == "1"


def otel_endpoint() -> str:
    return os.getenv("PRICING_OTEL_ENDPOINT", "http://otel-collector:4317")


def service_environment() -> str:
    return os.getenv("PRICING_ENVIRONMENT", "local")


def _bounded_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    value = int(raw)
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value
