"""Optional OpenTelemetry export. Business work continues when the collector is absent."""

from __future__ import annotations

import logging

from opentelemetry import trace
from opentelemetry.trace import Tracer

from .settings import otel_enabled, otel_endpoint, service_environment

logger = logging.getLogger(__name__)
_READY = False


def setup_telemetry(service_name: str) -> None:
    global _READY
    if not otel_enabled() or _READY:
        return
    try:
        from opentelemetry import metrics
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create(
            {
                "service.name": service_name,
                "deployment.environment": service_environment(),
            }
        )
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=otel_endpoint(), insecure=True, timeout=2),
                schedule_delay_millis=1000,
                max_export_batch_size=64,
                export_timeout_millis=2000,
                max_queue_size=512,
            )
        )
        trace.set_tracer_provider(provider)
        reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=otel_endpoint(), insecure=True, timeout=2),
            export_interval_millis=5000,
        )
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
        _READY = True
    except Exception:
        logger.exception("telemetry setup failed; continuing without export")


def tracer() -> Tracer:
    return trace.get_tracer("price_control")


def current_context() -> dict:
    if not otel_enabled():
        return {}
    try:
        from opentelemetry.propagate import inject

        carrier: dict[str, str] = {}
        inject(carrier)
        return carrier
    except Exception:
        logger.exception("trace context inject failed")
        return {}


def attached_context(carrier: dict | None):
    if not carrier or not otel_enabled():
        return None
    try:
        from opentelemetry.propagate import extract

        return extract(carrier)
    except Exception:
        logger.exception("trace context extract failed")
        return None


def instrument_app(app) -> None:
    if not otel_enabled():
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
    except Exception:
        logger.exception("request instrumentation failed")


def instrument_engine(engine) -> None:
    if not otel_enabled():
        return
    try:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
    except Exception:
        logger.exception("database instrumentation failed")


def record_job(status: str) -> None:
    if status not in {"succeeded", "failed", "retry"} or not otel_enabled():
        return
    try:
        from opentelemetry import metrics

        counter = metrics.get_meter("price_control").create_counter("import_jobs")
        counter.add(1, {"status": status})
    except Exception:
        logger.exception("job metric failed")
