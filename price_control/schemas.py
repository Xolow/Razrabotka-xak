from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field

Risk = Literal["high", "medium", "low"]
CheckStatus = Literal["open", "confirmed", "dismissed", "resolved"]


class Page[T](BaseModel):
    total: int
    offset: int
    limit: int
    items: list[T]


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BatchResult(Record):
    id: UUID
    uploaded_at: datetime
    as_of: datetime
    timezone: str
    print_delay_minutes: int
    counts: dict[str, int | str]


class ImportIssueResult(Record):
    source: str
    part_id: str = ""
    row_number: int
    field: str
    code: str
    message: str


class CheckResult(Record):
    id: UUID
    batch_id: UUID
    store_id: str
    product_id: str
    started_at: datetime
    ended_at: datetime | None
    reason_codes: list[str]
    risk: Risk
    label_price: Decimal | None
    cash_price: Decimal | None
    label_type: str | None
    label_row: int | None
    cash_row: int | None
    complaint_ids: list[str]
    recommendation: str
    status: CheckStatus
    detected_at: datetime
    checked_at: datetime | None
    resolved_at: datetime | None
    evidence: dict

    @computed_field
    @property
    def cash_minus_label(self) -> Decimal | None:
        if self.cash_price is None or self.label_price is None:
            return None
        return self.cash_price - self.label_price


class AuditEvent(Record):
    previous_status: CheckStatus
    new_status: CheckStatus
    occurred_at: datetime
    note: str | None


class TimelineEvent(BaseModel):
    occurred_at: datetime
    kind: str
    title: str
    detail: str


class CheckDetail(CheckResult):
    inputs: dict[str, list[dict]]
    history: list[AuditEvent]
    timeline: list[TimelineEvent] = Field(default_factory=list)


class PriorityCheck(CheckResult):
    priority_reasons: list[str]


class HeatCell(BaseModel):
    day: str
    count: int | None


class HeatRow(BaseModel):
    store_id: str
    cells: list[HeatCell]


class Heatmap(BaseModel):
    days: list[str]
    rows: list[HeatRow]


class CompareItem(BaseModel):
    store_id: str
    product_id: str
    previous_label: Decimal | None = None
    previous_cash: Decimal | None = None
    current_label: Decimal | None = None
    current_cash: Decimal | None = None
    previous_check_id: UUID | None = None
    previous_status: str | None = None


class CompareResult(BaseModel):
    previous_batch_id: UUID
    current_batch_id: UUID
    appeared: list[CompareItem]
    repeating: list[CompareItem]
    aligned: list[CompareItem]
    insufficient: list[CompareItem]
    appeared_total: int = 0
    repeating_total: int = 0
    aligned_total: int = 0
    insufficient_total: int = 0
    offset: int = 0
    limit: int = 100


class StatusUpdate(BaseModel):
    status: Literal["confirmed", "dismissed", "resolved"]
    note: str | None = Field(default=None, max_length=1000)


class JobError(BaseModel):
    code: str
    message: str


class ImportJobResult(BaseModel):
    job_id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    phase: Literal["queued", "parsing", "analyzing", "saving", "completed"]
    attempt: int
    batch_id: UUID | None
    created_at: datetime
    updated_at: datetime
    error: JobError | None


class Measures(BaseModel):
    potential_discrepancies: int
    checks: int
    checked_with_outcome: int
    confirmed_checks: int
    confirmed_share: float | None
    resolved_checks: int
    average_resolution_minutes: float | None
    price_complaints: int
    comparable_promo_positions: int
    promo_positions_with_discrepancies: int
    promo_discrepancy_share: float | None
    price_difference_episodes: int = 0
    price_difference_pairs: int = 0
    price_confirmed_numerator: int = 0
    price_confirmed_denominator: int = 0
    price_confirmed_share: float | None = None
    price_resolved_checks: int = 0
    price_average_resolution_minutes: float | None = None


class StoreMeasures(Measures):
    store_id: str
    risk: Risk | Literal["none"]
    open_checks_by_risk: dict[Risk, int]


class Summary(Measures):
    batch_id: UUID
    as_of: datetime
    stores: list[StoreMeasures]


class ShiftPlan(BaseModel):
    store_id: str
    requested: int
    available: int
    total: int
    offset: int
    limit: int
    note: str | None = None
    rule: str
    items: list[PriorityCheck]


class IncidentGroup(BaseModel):
    id: str
    price_list: str
    direction: str
    window_start: datetime
    window_end: datetime
    stores: int
    positions: int
    episodes: int = 0
    title: str
    recommendation: str
    store_ids: list[str] = Field(default_factory=list)


class IncidentPage(BaseModel):
    availability: Literal["ok", "empty", "insufficient"]
    window_minutes: int
    min_stores: int
    boundary: str
    rule: str
    eligible_episodes: int
    total: int
    offset: int
    limit: int
    groups: list[IncidentGroup]


class IncidentDetail(BaseModel):
    id: str
    title: str
    price_list: str
    direction: str
    window_start: datetime
    window_end: datetime
    stores: int
    positions: int
    rule: str
    recommendation: str
    total: int
    offset: int
    limit: int
    items: list[CheckResult]


class ReplayResult(BaseModel):
    check_id: UUID
    batch_id: UUID
    store_id: str
    product_id: str
    timezone: str
    as_of: datetime
    range_start: datetime | None
    range_end: datetime
    comparison_state: Literal["no_data", "missing_price", "blocked", "matched", "mismatch"]
    label_price: Decimal | None
    cash_price: Decimal | None
    cash_minus_label: Decimal | None
    label_changed_at: datetime | None
    cash_active_from: datetime | None
    label_printed_at: datetime | None
    print_state: Literal[
        "unavailable",
        "waiting",
        "overdue",
        "printed_on_time",
        "printed_late",
        "invalid",
    ]
    reason_codes: list[str]
    risk: Risk | None
    recommendation: str | None
    events: list[TimelineEvent]
    legacy_block_without_timestamp: bool


class IncidentStatusCounts(BaseModel):
    open: int
    confirmed: int
    resolved: int
    dismissed: int


class IncidentStoreRow(BaseModel):
    store_id: str
    positions: int
    episodes: int
    first_cash_active_from: datetime
    first_mismatch_at: datetime
    first_confirmed_at: datetime | None
    first_resolved_at: datetime | None
    status_counts: IncidentStatusCounts
    check_id: UUID


class IncidentTimeline(BaseModel):
    id: str
    price_list: str
    direction: str
    timezone: str
    window_start: datetime
    window_end: datetime
    axis_start: datetime
    axis_end: datetime
    total: int
    offset: int
    limit: int
    items: list[IncidentStoreRow]


class QualityCell(BaseModel):
    day: str
    state: Literal["measured", "no_data"]
    observed: int | None = None
    comparable: int | None = None
    coverage: float | None = None
    missing_price: int | None = None
    conflict: int | None = None
    invalid: int | None = None
    discrepancies: int | None = None
    complaints: int | None = None


class QualityRow(BaseModel):
    store_id: str
    cells: list[QualityCell]


class QualityMap(BaseModel):
    mode: Literal["quality"]
    rule: str
    days: list[str]
    rows: list[QualityRow]


class QualityBlockEvent(BaseModel):
    reason: Literal["invalid", "conflict"]
    source: str
    row_number: int
    occurred_at: datetime | None = None
    part_id: str = ""


class QualityPair(BaseModel):
    store_id: str
    product_id: str
    primary: str
    reasons: list[str]
    discrepancy: bool
    label_price: Decimal | None = None
    cash_price: Decimal | None = None
    label_row: int | None = None
    cash_row: int | None = None
    part_id: str = ""
    complaints: int = 0
    block_events: list[QualityBlockEvent] = Field(default_factory=list)


class QualityDetail(BaseModel):
    store_id: str
    day: str
    rule: str
    total: int
    offset: int
    limit: int
    items: list[QualityPair]
