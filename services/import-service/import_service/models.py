from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from club.db import Base
from sqlalchemy.orm import Mapped, mapped_column


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(sa.String(255))
    file_type: Mapped[str] = mapped_column(sa.String(20))
    status: Mapped[str] = mapped_column(sa.String(20), server_default="pending")
    total_rows: Mapped[int]
    processed_rows: Mapped[int] = mapped_column(server_default="0")
    imported_rows: Mapped[int] = mapped_column(server_default="0")
    duplicate_rows: Mapped[int] = mapped_column(server_default="0")
    error_count: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    dispatch_after: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    publish_errors: Mapped[int] = mapped_column(server_default="0")
    failure_reason: Mapped[str | None] = mapped_column(sa.String(300))


class ImportError(Base):
    __tablename__ = "import_errors"

    job_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    row_number: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str | None] = mapped_column(sa.String(100))
    code: Mapped[str] = mapped_column(sa.String(100))
    message: Mapped[str] = mapped_column(sa.String(300))
    conflicting_external_id: Mapped[str | None] = mapped_column(sa.String(100))
