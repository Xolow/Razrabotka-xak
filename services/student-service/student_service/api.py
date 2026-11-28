from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from club.security import internal, organizer
from club.web import ApiError, Page
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from student_service.models import Student
from student_service.schemas import (
    ImportedStudentRecord,
    StudentCreate,
    StudentImport,
    StudentLookup,
    StudentLookupResult,
    StudentRecord,
    StudentSnapshot,
    StudentUpdate,
)
from student_service.service import (
    create_student,
    find_external,
    get_student,
    list_students,
    update_student,
)

public = APIRouter(prefix="/api/v1/students", tags=["students"], dependencies=[Depends(organizer)])
private = APIRouter(
    prefix="/internal/students", dependencies=[Depends(internal)], include_in_schema=False
)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.database.sessions() as session:
        yield session


Db = Annotated[AsyncSession, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
ImportKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=150)]


@public.get("", response_model=Page[StudentRecord])
async def students(
    db: Db,
    q: Annotated[str | None, Query(max_length=300)] = None,
    group_name: Annotated[str | None, Query(max_length=100)] = None,
    include_archived: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[StudentRecord]:
    return await list_students(db, q, group_name, include_archived, limit, offset)


@public.post("", response_model=StudentRecord, status_code=201)
async def create(data: StudentCreate, db: Db) -> Student:
    student, _ = await create_student(db, data)
    return student


@public.get("/{student_id}", response_model=StudentRecord)
@private.get("/{student_id:uuid}", response_model=StudentRecord)
async def detail(student_id: UUID, db: Db) -> Student:
    return await get_student(db, student_id)


@public.patch("/{student_id}", response_model=StudentRecord)
async def edit(student_id: UUID, data: StudentUpdate, db: Db) -> Student:
    return await update_student(db, student_id, data)


@public.delete("/{student_id}", status_code=204)
async def delete(student_id: UUID, db: Db) -> Response:
    await update_student(db, student_id, StudentUpdate(archived=True))
    return Response(status_code=204)


@private.get("/by-external/{external_id:path}", response_model=ImportedStudentRecord)
async def external(external_id: str, db: Db) -> Student:
    student = await find_external(db, external_id)
    if student is None:
        raise ApiError(404, "STUDENT_NOT_FOUND", "Студент не найден")
    return student


@private.get("/snapshot", response_model=StudentSnapshot)
async def snapshot(db: Db) -> StudentSnapshot:
    rows = await db.scalars(select(Student).order_by(Student.id))
    return StudentSnapshot.model_validate({"students": list(rows)})


@private.post("/import", response_model=StudentRecord, status_code=201)
async def import_one(
    data: StudentImport,
    response: Response,
    db: Db,
    import_key: ImportKey = None,
) -> Student:
    student, created = await create_student(db, data, imported=True, import_key=import_key)
    if not created:
        response.status_code = 200
        if import_key is not None and student.import_key == import_key:
            response.headers["X-Import-Recovered"] = "1"
    return student


@private.post("/query", response_model=StudentLookupResult)
async def query_students(data: StudentLookup, db: Db) -> StudentLookupResult:
    rows = await db.scalars(select(Student).where(Student.id.in_(data.ids)).order_by(Student.id))
    return StudentLookupResult.model_validate({"students": list(rows)})
