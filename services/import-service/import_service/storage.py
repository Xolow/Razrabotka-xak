import os
from pathlib import Path
from uuid import UUID

from club.web import ApiError
from fastapi import UploadFile

from .workbook import MAX_FILE_SIZE


async def read_upload(file: UploadFile) -> tuple[str, bytes]:
    try:
        filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(char for char in filename if ord(char) >= 32 and ord(char) != 127)
        if not name.lower().endswith(".xlsx") or len(name) > 255:
            raise ApiError(422, "INVALID_IMPORT_FILE", "Загрузите файл с расширением .xlsx")
        data = await file.read(MAX_FILE_SIZE + 1)
        if len(data) > MAX_FILE_SIZE:
            raise ApiError(413, "IMPORT_FILE_TOO_LARGE", "Размер файла превышает 10 МБ")
        return name, data
    finally:
        await file.close()


def source_path(directory: Path, job_id: UUID) -> Path:
    return directory / f"{job_id}.xlsx"


def save_source(directory: Path, job_id: UUID, data: bytes) -> None:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = source_path(directory, job_id)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        path.unlink(missing_ok=True)
        raise
