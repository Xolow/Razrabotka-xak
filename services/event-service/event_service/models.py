from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from club.db import Base
from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column


class Status(StrEnum):
    REGISTERED = "REGISTERED"
    ATTENDED = "ATTENDED"
    CANCELLED = "CANCELLED"


class AttendanceAction(StrEnum):
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"


ACTIVE_STATUSES = (Status.REGISTERED, Status.ATTENDED)
ACTIVE_INDEX_CONDITION = text("status IN ('REGISTERED', 'ATTENDED')")
status_type = Enum(Status, name="registration_status", native_enum=False, create_constraint=True)


def utc_now() -> datetime:
    return datetime.now(UTC)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (CheckConstraint("capacity > 0", name="event_positive_capacity"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    external_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    event_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    location: Mapped[str] = mapped_column(String(300))
    capacity: Mapped[int]
    organizer: Mapped[str] = mapped_column(String(300))
    import_fingerprint: Mapped[str | None] = mapped_column(String(64))
    import_key: Mapped[str | None] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    attendance_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AttendanceHistory(Base):
    __tablename__ = "event_attendance_history"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"), index=True)
    action: Mapped[AttendanceAction] = mapped_column(
        Enum(
            AttendanceAction,
            name="event_attendance_action",
            native_enum=False,
            create_constraint=True,
        )
    )
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str | None] = mapped_column(String(300))


class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (
        Index(
            "uq_registrations_active_event_student",
            "event_id",
            "student_id",
            unique=True,
            postgresql_where=ACTIVE_INDEX_CONDITION,
            sqlite_where=ACTIVE_INDEX_CONDITION,
        ),
        Index("ix_registrations_event_status", "event_id", "status"),
        CheckConstraint(
            "cancelled_at IS NULL OR status = 'CANCELLED'", name="registration_cancellation_date"
        ),
        CheckConstraint(
            "attended_at IS NULL OR status = 'ATTENDED'", name="registration_attendance_date"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    external_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    student_id: Mapped[UUID] = mapped_column(index=True)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="RESTRICT"))
    status: Mapped[Status] = mapped_column(status_type)
    import_fingerprint: Mapped[str | None] = mapped_column(String(64))
    import_key: Mapped[str | None] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RegistrationHistory(Base):
    __tablename__ = "registration_history"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    registration_id: Mapped[UUID] = mapped_column(
        ForeignKey("registrations.id", ondelete="RESTRICT"), index=True
    )
    previous_status: Mapped[Status | None] = mapped_column(status_type)
    new_status: Mapped[Status] = mapped_column(status_type)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str | None] = mapped_column(String(300))
