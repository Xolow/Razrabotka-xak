from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily

registry = CollectorRegistry()
requests = Counter(
    "studentclub_http_requests",
    "HTTP responses",
    ("service", "method", "route", "status"),
    registry=registry,
)
duration = Histogram(
    "studentclub_http_duration_seconds",
    "HTTP latency",
    ("service", "method", "route"),
    registry=registry,
)
registration_requests = Counter(
    "studentclub_registration_requests",
    "Registration operations",
    ("service", "result"),
    registry=registry,
)
duplicates = Counter(
    "studentclub_registration_duplicates",
    "Rejected duplicate registrations",
    ("service",),
    registry=registry,
)


def render(service: str, values: dict[str, int]) -> tuple[bytes, str]:
    output = [generate_latest(registry)]
    for name, value in values.items():
        gauge = GaugeMetricFamily(name, name.replace("_", " "), labels=["service"])
        gauge.add_metric([service], value)
        output.append(generate_latest(_SingleMetric(gauge)))
    return b"".join(output), CONTENT_TYPE_LATEST


class _SingleMetric:
    def __init__(self, metric: GaugeMetricFamily):
        self.metric = metric

    def collect(self):
        yield self.metric
