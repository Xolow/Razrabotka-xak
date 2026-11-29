import hashlib
from datetime import datetime
from decimal import Decimal

from price_control.analysis_server import AnalysisService
from price_control.artifacts import dump_dataset, load_analysis
from price_control.files import Storage
from price_control.inputs import parse_sources
from price_control.proto import analysis_pb2


def test_analysis_service_writes_a_checked_result(tmp_path, pricing_sources):
    (tmp_path / "normalized").mkdir()
    (tmp_path / "results").mkdir()
    dataset = parse_sources(pricing_sources, "Europe/Moscow")
    body = dump_dataset(dataset)
    storage = Storage(tmp_path)
    key = "normalized/job/run/dataset.json"
    storage.write(key, body, "normalized")
    request = analysis_pb2.AnalyzeBatchRequest(
        job_id="job",
        run_id="run",
        attempt=1,
        input_schema_version="price-control.dataset.v1",
        input=analysis_pb2.ObjectRef(
            key=key,
            sha256=hashlib.sha256(body).hexdigest(),
            size_bytes=len(body),
            schema_version="price-control.dataset.v1",
        ),
        print_delay_minutes=120,
    )
    cutoff = datetime.fromisoformat("2026-01-07T10:00:00+03:00")
    request.as_of = cutoff.isoformat()
    payload, result_key = AnalysisService(storage)._calculate(request)
    result = load_analysis(payload, job_id="job", run_id="run", attempt=1)
    assert result_key == "results/job/run/analysis.json"
    [current] = [
        item
        for item in result.findings
        if (item.store_id, item.product_id) == ("S1", "P1") and item.ended_at is None
    ]
    assert current.cash_price - current.label_price == Decimal("6.25")
    assert current.printed_at == result.as_of == cutoff
    again, _ = AnalysisService(storage)._calculate(request)
    assert again == payload
