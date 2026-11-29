import hashlib
from datetime import datetime
from pathlib import Path

from price_control.analysis_server import AnalysisService
from price_control.artifacts import dump_dataset, load_analysis
from price_control.files import Storage
from price_control.inputs import parse_sources
from price_control.proto import analysis_pb2

ROOT = Path(__file__).parent / "fixtures" / "case_min"


def test_analysis_service_writes_a_checked_result(tmp_path):
    (tmp_path / "normalized").mkdir()
    (tmp_path / "results").mkdir()
    sources = {
        "labels": ("labels.csv", (ROOT / "labels.csv").read_bytes()),
        "cash_prices": ("cash_prices.csv", (ROOT / "cash_prices.csv").read_bytes()),
        "complaints": ("complaints.csv", (ROOT / "complaints.csv").read_bytes()),
    }
    dataset = parse_sources(sources, "Europe/Moscow")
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
    request.as_of = datetime.fromisoformat("2026-04-02T10:00:00+03:00").isoformat()
    payload, result_key = AnalysisService(storage)._calculate(request)
    result = load_analysis(payload, job_id="job", run_id="run", attempt=1)
    assert result_key == "results/job/run/analysis.json"
    assert any(item.store_id == "103" and item.product_id == "45002" for item in result.findings)
    again, _ = AnalysisService(storage)._calculate(request)
    assert again == payload
