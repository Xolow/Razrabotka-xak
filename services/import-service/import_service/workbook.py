import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite
from pathlib import Path
from typing import BinaryIO, Literal
from unicodedata import normalize
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

FileType = Literal["students", "events", "registrations"]
MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_EXPANDED_SIZE = 75 * 1024 * 1024
MAX_ROWS = 20_000
MAX_COLUMNS = 128

TITLES = {
    "students": "club_students",
    "events": "club_events",
    "registrations": "club_registrations",
}
REQUIRED = {
    "students": {
        "external_id": "id_студента",
        "full_name": "фио",
        "group_name": "группа",
        "contact": "контакт",
    },
    "events": {
        "external_id": "id_мероприятия",
        "title": "название",
        "event_datetime": "дата_и_время",
        "location": "площадка",
        "capacity": "вместимость",
        "organizer": "ответственный",
    },
    "registrations": {
        "external_id": "id_регистрации",
        "student_external_id": "id_студента",
        "event_external_id": "id_мероприятия",
        "status": "статус",
    },
}
OPTIONAL = {
    "student_full_name": "фио_студента",
    "event_title": "название_мероприятия",
    "registered_at": "дата_регистрации",
    "cancelled_at": "дата_отмены",
    "attended_at": "дата_посещения",
}
STATUSES = {
    "зарегистрирован": "REGISTERED",
    "посетил": "ATTENDED",
    "отменен": "CANCELLED",
    "registered": "REGISTERED",
    "attended": "ATTENDED",
    "cancelled": "CANCELLED",
}


class InvalidWorkbook(ValueError):
    pass


class InvalidRow(ValueError):
    pass


@dataclass(frozen=True)
class Issue:
    row_number: int
    external_id: str | None
    code: str
    message: str
    conflicting_external_id: str | None = None


@dataclass(frozen=True)
class Row:
    number: int
    external_id: str | None
    values: dict | None = None
    issue: Issue | None = None


def clean_text(value: str) -> str:
    return " ".join(normalize("NFC", value).split())


def canon_text(value: str) -> str:
    return clean_text(value).casefold().replace("ё", "е")


def _header(value) -> str:
    if not isinstance(value, str):
        return ""
    return canon_text(value).replace(" ", "_")


def _columns(header: tuple, kind: FileType) -> dict[str, int]:
    required = REQUIRED[kind]
    aliases = required | (OPTIONAL if kind == "registrations" else {})
    result = {}
    for field, label in aliases.items():
        candidates = {_header(label), field}
        hits = [num for num, cell in enumerate(header) if _header(cell) in candidates]
        if len(hits) > 1:
            raise InvalidWorkbook(f"Столбец «{label}» встречается несколько раз")
        if hits:
            result[field] = hits[0]
        elif field in required:
            raise InvalidWorkbook(f"Отсутствует обязательный столбец «{label}»")
    return result


def _blank(value) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def _text(value, maximum: int) -> str:
    if not isinstance(value, str) or not clean_text(value):
        raise InvalidRow("Требуется непустое текстовое значение")
    cleaned = clean_text(value)
    if len(cleaned) > maximum or any(ord(char) < 32 for char in cleaned):
        raise InvalidRow(f"Допускается до {maximum} символов без управляющих знаков")
    return cleaned


def _identifier(value) -> str:
    if isinstance(value, float) and isfinite(value) and value.is_integer():
        value = int(value)
    if type(value) is int:
        value = str(value)
    return _text(value, 100)


def _capacity(value) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip()):
        value = int(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if type(value) is not int or not 0 < value <= 2_147_483_647:
        raise InvalidRow("Вместимость должна быть положительным целым числом")
    return value


def _datetime(value, zone: ZoneInfo) -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        try:
            if not re.search(r"\d:\d", cleaned):
                raise ValueError
            value = datetime.fromisoformat(cleaned)
        except ValueError:
            for form in ("%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S"):
                try:
                    value = datetime.strptime(cleaned, form)
                    break
                except ValueError:
                    continue
    if isinstance(value, date) and not isinstance(value, datetime):
        raise InvalidRow("Требуется дата со временем")
    if not isinstance(value, datetime):
        raise InvalidRow("Укажите дату и время")
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone)
    try:
        value.astimezone(UTC)
    except OverflowError as exc:
        raise InvalidRow("Дата и время выходят за допустимый диапазон") from exc
    return value.isoformat()


def _status(value) -> str:
    status = STATUSES.get(canon_text(value)) if isinstance(value, str) else None
    if status is None:
        raise InvalidRow("Неизвестный статус регистрации")
    return status


def _convert(field, value, zone):
    if field.endswith("external_id"):
        return _identifier(value)
    if field == "capacity":
        return _capacity(value)
    if field == "status":
        return _status(value)
    if field == "event_datetime" or field.endswith("_at"):
        return _datetime(value, zone)
    maximum = {"group_name": 100, "contact": 500}.get(field, 300)
    return _text(value, maximum)


def _invalid(number, external_id, code, message) -> Row:
    return Row(number, external_id, issue=Issue(number, external_id, code, message))


def _parse_row(number, cells, columns, kind, zone) -> Row:
    external_id = None
    data = {}
    fields = REQUIRED[kind] | OPTIONAL
    for field, index in columns.items():
        cell = cells[index] if index < len(cells) else None
        value = cell.value if cell is not None else None
        if field in OPTIONAL and _blank(value):
            continue
        try:
            if cell is not None and cell.data_type in {"f", "e"}:
                raise InvalidRow("Формулы и ошибки Excel не допускаются")
            data[field] = _convert(field, value, zone)
            if field == "external_id":
                external_id = data[field]
        except InvalidRow as exc:
            return _invalid(number, external_id, "VALIDATION_ERROR", f"{fields[field]} — {exc}")
    if kind == "registrations":
        cancellation = data.get("cancelled_at")
        attendance = data.get("attended_at")
        registered = data.get("registered_at")
        if (
            cancellation
            and data["status"] != "CANCELLED"
            or attendance
            and data["status"] != "ATTENDED"
        ):
            return _invalid(
                number, external_id, "VALIDATION_ERROR", "Дата действия не соответствует статусу"
            )
        transition = cancellation or attendance
        if (
            transition
            and registered
            and datetime.fromisoformat(transition) < datetime.fromisoformat(registered)
        ):
            return _invalid(
                number, external_id, "VALIDATION_ERROR", "Дата действия раньше даты регистрации"
            )
    return Row(number, external_id, data)


def _check_archive(source: BinaryIO):
    with ZipFile(source) as archive:
        names = archive.namelist()
        files = archive.infolist()
        if (
            len(files) > 500
            or len(names) != len(set(names))
            or sum(item.file_size for item in files) > MAX_EXPANDED_SIZE
            or any(item.flag_bits & 1 for item in files)
        ):
            raise InvalidWorkbook("Превышены ограничения Excel-файла или файлы защищены паролем")
        if "xl/workbook.xml" not in names or any("vbaproject" in name.casefold() for name in names):
            raise InvalidWorkbook("Загрузите рабочую книгу .xlsx без макросов")


def read_workbook(source: BinaryIO | Path, kind: FileType, zone: ZoneInfo) -> list[Row]:
    if isinstance(source, Path):
        with source.open("rb") as file:
            return read_workbook(file, kind, zone)
    try:
        _check_archive(source)
        book = load_workbook(source, read_only=True, data_only=False, keep_links=False)
        try:
            title = TITLES[kind]
            if title in book.sheetnames:
                sheet = book[title]
            elif len(book.worksheets) == 1:
                sheet = book.worksheets[0]
            else:
                raise InvalidWorkbook(f"Рабочая книга должна содержать лист «{title}»")
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > MAX_COLUMNS:
                raise InvalidWorkbook("Превышен предел количества строк или столбцов")
            sheet.reset_dimensions()
            raw = sheet.iter_rows(max_col=MAX_COLUMNS)
            header_values = tuple(cell.value for cell in next(raw, ()))
            columns = _columns(header_values, kind)
            rows = []
            for number, cells in enumerate(raw, 2):
                if number > MAX_ROWS + 1:
                    raise InvalidWorkbook(f"Допускается до {MAX_ROWS} строк данных")
                if any(not _blank(cell.value) for cell in cells):
                    rows.append(_parse_row(number, cells, columns, kind, zone))
            return rows
        finally:
            book.close()
    except (
        BadZipFile,
        DefusedXmlException,
        InvalidFileException,
        ParseError,
        KeyError,
        TypeError,
        OverflowError,
        RuntimeError,
        OSError,
    ) as exc:
        raise InvalidWorkbook("Файл Excel повреждён или имеет неверный формат") from exc
