"""Stateless calculation process. It never opens PostgreSQL or RabbitMQ."""

from __future__ import annotations

import hashlib
import logging
import os
from concurrent import futures
from pathlib import Path

import grpc

from .analysis import analyze
from .artifacts import (
    ANALYSIS_SCHEMA,
    DATASET_SCHEMA,
    ArtifactError,
    dump_analysis,
    load_dataset,
    load_time,
)
from .files import MAX_ARTIFACT_BYTES, Storage
from .proto import analysis_pb2, analysis_pb2_grpc
from .settings import storage_root

logger = logging.getLogger(__name__)


class AnalysisService(analysis_pb2_grpc.AnalysisServicer):
    def __init__(self, storage: Storage):
        self.storage = storage

    def Health(self, request, context):
        return analysis_pb2.HealthResponse(status="ok")

    def AnalyzeBatch(self, request, context):
        try:
            payload, key = self._calculate(request)
            digest = hashlib.sha256(payload).hexdigest()
        except (ArtifactError, ValueError):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid artifact")
            return None
        except OSError:
            logger.exception(
                "analysis storage failed job=%s run=%s", request.job_id, request.run_id
            )
            context.abort(grpc.StatusCode.UNAVAILABLE, "storage unavailable")
            return None
        return analysis_pb2.AnalyzeBatchResponse(
            job_id=request.job_id,
            run_id=request.run_id,
            attempt=request.attempt,
            result_schema_version=ANALYSIS_SCHEMA,
            result=analysis_pb2.ObjectRef(
                key=key,
                sha256=digest,
                size_bytes=len(payload),
                schema_version=ANALYSIS_SCHEMA,
            ),
            as_of=load_result_time(payload),
            check_count=load_result_count(payload),
        )

    def _calculate(self, request) -> tuple[bytes, str]:
        if request.input.schema_version != DATASET_SCHEMA:
            raise ArtifactError("unsupported input schema")
        if request.input.size_bytes > MAX_ARTIFACT_BYTES:
            raise ArtifactError("input is too large")
        key = f"results/{request.job_id}/{request.run_id}/analysis.json"
        self.storage.resolve(key, "results")
        existing = self._existing(key, request)
        if existing is not None:
            return existing, key
        raw = self.storage.read_checked(
            request.input.key,
            request.input.sha256,
            request.input.size_bytes,
            "normalized",
        )
        dataset = load_dataset(raw)
        as_of = load_time(request.as_of) if request.HasField("as_of") else None
        result = analyze(
            dataset,
            as_of=as_of,
            print_delay_minutes=request.print_delay_minutes,
        )
        payload = dump_analysis(
            result,
            job_id=request.job_id,
            run_id=request.run_id,
            attempt=request.attempt,
        )
        self.storage.write(key, payload, "results")
        return payload, key

    def _existing(self, key: str, request) -> bytes | None:
        try:
            path = self.storage.resolve(key, "results")
        except ValueError:
            return None
        if not path.is_file():
            return None
        data = path.read_bytes()
        loaded = load_dataset_result(data, request)
        if loaded is None:
            raise ArtifactError("stored result does not match the attempt")
        return data


def load_result_time(payload: bytes) -> str:
    from .artifacts import _object

    body = _object(payload, ANALYSIS_SCHEMA)
    value = body.get("as_of")
    if not isinstance(value, str):
        raise ArtifactError("missing as_of")
    return value


def load_result_count(payload: bytes) -> int:
    from .artifacts import _object

    body = _object(payload, ANALYSIS_SCHEMA)
    findings = body.get("findings")
    if not isinstance(findings, list):
        raise ArtifactError("missing findings")
    return len(findings)


def load_dataset_result(data: bytes, request) -> dict | None:
    from .artifacts import _object

    try:
        body = _object(data, ANALYSIS_SCHEMA)
    except ArtifactError:
        return None
    if (
        body.get("job_id") != request.job_id
        or body.get("run_id") != request.run_id
        or body.get("attempt") != request.attempt
    ):
        return None
    return body


def assert_isolated(root: Path) -> None:
    raw = root / "raw"
    if os.access(raw, os.R_OK | os.X_OK):
        raise SystemExit("analysis must not read raw inputs")
    normalized = root / "normalized"
    results = root / "results"
    if not os.access(normalized, os.R_OK | os.X_OK):
        raise SystemExit("analysis cannot read normalized inputs")
    if not os.access(results, os.W_OK | os.X_OK):
        raise SystemExit("analysis cannot write results")


def serve() -> None:
    logging.basicConfig(level=os.getenv("PRICING_LOG_LEVEL", "INFO"))
    os.umask(0o007)
    from .observability import setup_telemetry

    setup_telemetry("price-control-analysis")
    root = storage_root()
    assert_isolated(root)
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4),
        options=[
            ("grpc.max_send_message_length", 4 * 1024 * 1024),
            ("grpc.max_receive_message_length", 4 * 1024 * 1024),
        ],
    )
    analysis_pb2_grpc.add_AnalysisServicer_to_server(AnalysisService(Storage(root)), server)
    port = os.getenv("PRICING_GRPC_PORT", "50051")
    server.add_insecure_port(f"0.0.0.0:{port}")
    server.start()
    logger.info("analysis listening on %s", port)
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
