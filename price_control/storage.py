"""Persistent records for price-control imports and inspection workflows."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    URL,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    true,
)
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Batch(Base):
    __tablename__ = "price_batches"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    print_delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone: Mapped[str] = mapped_column(String(128), nullable=False)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    __table_args__ = (CheckConstraint("print_delay_minutes >= 0", name="ck_batch_print_delay"),)


class SourceRow(Base):
    __tablename__ = "price_source_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    product_id: Mapped[str] = mapped_column(String(255), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        UniqueConstraint("batch_id", "kind", "part_id", "row_number", name="uq_source_row"),
        Index("ix_source_part", "batch_id", "part_id", "kind"),
        CheckConstraint("row_number > 0", name="ck_source_row_number"),
        Index("ix_source_pair_time", "batch_id", "store_id", "product_id", "occurred_at"),
    )


class ImportIssue(Base):
    __tablename__ = "price_import_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    field: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(128), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)


class Check(Base):
    __tablename__ = "price_checks"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    product_id: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    risk: Mapped[str] = mapped_column(String(64), nullable=False)
    label_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    cash_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    label_type: Mapped[str | None] = mapped_column(String(128))
    label_row: Mapped[int | None] = mapped_column(Integer)
    cash_row: Mapped[int | None] = mapped_column(Integer)
    complaint_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="open")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    cash_source: Mapped[str | None] = mapped_column(String(255))
    cash_active_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ck_check_interval"),
        Index("ix_check_batch_status", "batch_id", "status"),
        Index("ix_check_pair", "batch_id", "store_id", "product_id"),
        Index("ix_check_cash_window", "batch_id", "cash_source", "cash_active_from"),
        Index("ix_check_part", "batch_id", "part_id"),
    )


class CheckEvent(Base):
    __tablename__ = "price_check_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    check_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_checks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_status: Mapped[str] = mapped_column(String(64), nullable=False)
    new_status: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    run_id: Mapped[UUID | None] = mapped_column(Uuid)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("price_batches.id"), index=True)
    delivery_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    print_delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    timezone: Mapped[str] = mapped_column(String(128), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    trace_context: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_import_job_status",
        ),
        CheckConstraint(
            "phase IN ('queued', 'parsing', 'analyzing', 'saving', 'completed')",
            name="ck_import_job_phase",
        ),
        CheckConstraint("attempt >= 0", name="ck_import_job_attempt"),
        CheckConstraint(
            "status <> 'succeeded' OR batch_id IS NOT NULL",
            name="ck_import_job_success",
        ),
        CheckConstraint(
            "status <> 'running' OR (run_id IS NOT NULL AND lease_until IS NOT NULL)",
            name="ck_import_job_running",
        ),
        Index("ix_import_job_created", "created_at", "id"),
        Index("ix_import_job_lease", "status", "lease_until"),
        Index("ix_import_job_ready", "status", "next_run_at"),
    )


class ImportOutbox(Base):
    __tablename__ = "import_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("job_id", "generation", name="uq_outbox_generation"),
        Index("ix_outbox_pending", "published_at", "lease_until"),
    )


class QualityDay(Base):
    """Coverage of one store and one local day, summed across parts at read time."""

    __tablename__ = "price_quality_days"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False
    )
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    observed: Mapped[int] = mapped_column(Integer, nullable=False)
    comparable: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_price: Mapped[int] = mapped_column(Integer, nullable=False)
    conflict: Mapped[int] = mapped_column(Integer, nullable=False)
    invalid: Mapped[int] = mapped_column(Integer, nullable=False)
    discrepancies: Mapped[int] = mapped_column(Integer, nullable=False)
    complaints: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("batch_id", "part_id", "store_id", "day", name="uq_quality_day"),
        Index("ix_quality_batch", "batch_id", "store_id", "day"),
    )


class PairBlock(Base):
    """Why a store–product pair cannot be compared. Written with the import."""

    __tablename__ = "price_pair_blocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False
    )
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    product_id: Mapped[str] = mapped_column(String(255), nullable=False)
    reasons: Mapped[str] = mapped_column(String(64), nullable=False)
    events: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("batch_id", "store_id", "product_id", name="uq_pair_block"),
        Index("ix_pair_block_store", "batch_id", "store_id"),
    )


class PairState(Base):
    """Latest comparable state of a pair. Status follows the employee's check."""

    __tablename__ = "price_pair_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_batches.id", ondelete="CASCADE"), nullable=False
    )
    part_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    store_id: Mapped[str] = mapped_column(String(255), nullable=False)
    product_id: Mapped[str] = mapped_column(String(255), nullable=False)
    label_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    cash_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str | None] = mapped_column(String(64))
    check_id: Mapped[UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        UniqueConstraint("batch_id", "store_id", "product_id", name="uq_pair_state"),
        Index("ix_pair_state_kind", "batch_id", "kind"),
    )


class ManifestJob(Base):
    """One CLI manifest import. Parts can be continued after a failure."""

    __tablename__ = "price_manifest_jobs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("price_batches.id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ManifestPart(Base):
    __tablename__ = "price_manifest_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("price_manifest_jobs.id", ondelete="CASCADE"), nullable=False
    )
    part_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    counts: Mapped[dict | None] = mapped_column(JSON)
    metrics: Mapped[dict | None] = mapped_column(JSON)

    __table_args__ = (UniqueConstraint("job_id", "part_key", name="uq_manifest_part"),)


class Database:
    def __init__(self, url: str | URL):
        self.engine = create_async_engine(url)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_schema(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()
