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
    counts: dict[str, int]


class ImportIssueResult(Record):
    source: str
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
