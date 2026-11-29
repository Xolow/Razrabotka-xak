"""gRPC client used by the worker. Message bodies carry references, not spreadsheets."""

from __future__ import annotations

import grpc

from .artifacts import DATASET_SCHEMA, dump_time
from .proto import analysis_pb2, analysis_pb2_grpc

RETRYABLE = frozenset(
    {
        grpc.StatusCode.UNAVAILABLE,
        grpc.StatusCode.DEADLINE_EXCEEDED,
        grpc.StatusCode.RESOURCE_EXHAUSTED,
        grpc.StatusCode.ABORTED,
    }
)


class AnalysisCallError(Exception):
    def __init__(self, retryable: bool, message: str):
        self.retryable = retryable
        self.message = message
        super().__init__(message)


def analyze_reference(
    *,
    target: str,
    job_id: str,
    run_id: str,
    attempt: int,
    key: str,
    digest: str,
    size: int,
    as_of,
    print_delay_minutes: int,
    timeout: int,
):
    options = [
        ("grpc.max_send_message_length", 4 * 1024 * 1024),
        ("grpc.max_receive_message_length", 4 * 1024 * 1024),
    ]
    channel = grpc.insecure_channel(target, options=options)
    try:
        stub = analysis_pb2_grpc.AnalysisStub(channel)
        request = analysis_pb2.AnalyzeBatchRequest(
            job_id=job_id,
            run_id=run_id,
            attempt=attempt,
            input_schema_version=DATASET_SCHEMA,
            input=analysis_pb2.ObjectRef(
                key=key,
                sha256=digest,
                size_bytes=size,
                schema_version=DATASET_SCHEMA,
            ),
            print_delay_minutes=print_delay_minutes,
        )
        if as_of is not None:
            request.as_of = dump_time(as_of)
        try:
            return stub.AnalyzeBatch(request, timeout=timeout)
        except grpc.RpcError as exc:
            retryable = exc.code() in RETRYABLE
            message = (
                "Сервис расчёта временно недоступен."
                if retryable
                else "Результат расчёта не прошёл проверку. Загрузка не сохранена."
            )
            raise AnalysisCallError(retryable, message) from exc
    finally:
        channel.close()


def analysis_healthy(target: str, timeout: float = 3) -> bool:
    channel = grpc.insecure_channel(target)
    try:
        stub = analysis_pb2_grpc.AnalysisStub(channel)
        response = stub.Health(analysis_pb2.HealthRequest(), timeout=timeout)
        return response.status == "ok"
    except grpc.RpcError:
        return False
    finally:
        channel.close()
