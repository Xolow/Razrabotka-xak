from datetime import UTC, datetime
from hashlib import sha256
from json import dumps
from uuid import UUID

from club.identifiers import allocate_identifier
from club.outbox import emit
from club.web import ApiError, Page
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from student_service.models import Student
from student_service.schemas import (
    StudentCreate,
    StudentRecord,
    StudentSnapshotRecord,
    StudentUpdate,
)


async def get_student(session: AsyncSession, student_id: UUID, *, lock: bool = False) -> Student:
    student = await session.get(Student, student_id, with_for_update=lock)
    if student is None:
        raise ApiError(404, "STUDENT_NOT_FOUND", "Студент не найден")
    return student


async def find_external(session: AsyncSession, external_id: str) -> Student | None:
    return await session.scalar(select(Student).where(Student.external_id == external_id))


async def list_students(
    session: AsyncSession,
    q: str | None,
    group_name: str | None,
    include_archived: bool,
    limit: int,
    offset: int,
) -> Page[StudentRecord]:
    filters = []
    if not include_archived:
        filters.append(Student.archived.is_(False))
    if q and (term := q.strip()):
        filters.append(
            or_(
                Student.full_name.icontains(term, autoescape=True),
                Student.external_id.icontains(term, autoescape=True),
                Student.id.cast(Student.external_id.type).icontains(term, autoescape=True),
            )
        )
    if group_name and (group := group_name.strip()):
        filters.append(func.lower(Student.group_name) == group.lower())
    total = await session.scalar(select(func.count()).select_from(Student).where(*filters))
    rows = await session.scalars(
        select(Student)
        .where(*filters)
        .order_by(Student.full_name, Student.id)
        .offset(offset)
        .limit(limit)
    )
    return Page[StudentRecord](
        items=[StudentRecord.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def create_student(
    session: AsyncSession,
    data: StudentCreate,
    *,
    imported: bool = False,
    import_key: str | None = None,
) -> tuple[Student, bool]:
    fingerprint = None
    if imported:
        canonical = dumps(
            data.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        fingerprint = sha256(canonical.encode()).hexdigest()
    values = data.model_dump()
    try:
        async with session.begin():
            values["external_id"] = await allocate_identifier(
                session, "СТ-", requested=values.get("external_id")
            )
            student = Student(**values, import_fingerprint=fingerprint, import_key=import_key)
            session.add(student)
            await session.flush()
            emit(
                session,
                "student.created",
                StudentSnapshotRecord.model_validate(student).model_dump(mode="json"),
            )
    except IntegrityError:
        existing = await find_external(session, data.external_id) if data.external_id else None
        if existing is None:
            raise
        if imported and existing.import_fingerprint == fingerprint:
            return existing, False
        raise ApiError(
            409,
            "EXTERNAL_ID_CONFLICT",
            "Студент с таким исходным идентификатором уже существует",
            {"conflicting_external_id": existing.external_id},
        ) from None
    return student, True


async def update_student(session: AsyncSession, student_id: UUID, data: StudentUpdate) -> Student:
    async with session.begin():
        student = await get_student(session, student_id, lock=True)
        changed = {
            key: value
            for key, value in data.model_dump(exclude_unset=True).items()
            if getattr(student, key) != value
        }
        if changed:
            for key, value in changed.items():
                setattr(student, key, value)
            student.updated_at = datetime.now(UTC)
            emit(
                session,
                "student.updated",
                StudentSnapshotRecord.model_validate(student).model_dump(mode="json"),
            )
    return student
