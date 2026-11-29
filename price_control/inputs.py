"""Safe, row-addressable ingestion of price-control source files."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openpyxl import load_workbook

from .observation import ObservationPeriod


class InputError(ValueError):
    """The input file cannot be interpreted structurally."""


@dataclass(frozen=True)
class LabelRow:
    store_id: str
    product_id: str
    price_label: Decimal
    label_type: str
    changed_at: datetime
    printed_at: datetime | None
    source: str
    row_number: int


@dataclass(frozen=True)
class CashRow:
    store_id: str
    product_id: str
    cash_price: Decimal
    active_from: datetime
    source_price_list: str
    row_number: int


@dataclass(frozen=True)
class ComplaintRow:
    case_id: str
    store_id: str
    product_id: str
    complaint_time: datetime
    text: str
    row_number: int


@dataclass(frozen=True)
class Issue:
    source: str
    row_number: int
    field: str
    code: str
    message: str
    part_id: str = ""


@dataclass(frozen=True)
class PriceBlockEvent:
    reason: str
    occurred_at: datetime | None
    source: str
    row_number: int
    part_id: str = ""


@dataclass
class Dataset:
    labels: list[LabelRow] = field(default_factory=list)
    cash_prices: list[CashRow] = field(default_factory=list)
    complaints: list[ComplaintRow] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    blocked_positions: set[tuple[str, str]] = field(default_factory=set)
    blocked_invalid: set[tuple[str, str]] = field(default_factory=set)
    blocked_conflict: set[tuple[str, str]] = field(default_factory=set)
    block_times: dict[tuple[str, str], list[datetime]] = field(default_factory=dict)
    part_id: str = ""
    price_blocks: dict[tuple[str, str], list[PriceBlockEvent]] = field(default_factory=dict)


HEADERS = {
    "labels": (
        "store_id",
        "product_id",
        "price_label",
        "label_type",
        "changed_at",
        "printed_at",
        "source",
    ),
    "cash_prices": ("store_id", "product_id", "cash_price", "active_from", "source_price_list"),
    "complaints": ("case_id", "store_id", "product_id", "complaint_time", "text"),
}
PRIMARY_TIMES = {
    "labels": "changed_at",
    "cash_prices": "active_from",
    "complaints": "complaint_time",
}
MAX_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED = 100 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 100
IDENTIFIER_FIELDS = {"store_id", "product_id", "case_id"}
PLACEHOLDERS = {"null", "unknown", "none", "n/a", "nan"}
IDENTIFIER_FORMAT = re.compile(r"[^\W_]+(?:[-_][^\W_]+)*")
PARTICIPANT_CODES = {
    "store_id": {str(number) for number in range(101, 116)},
    "product_id": {str(number) for number in range(45001, 45301)},
}
PARTICIPANT_LABEL_TYPES = {"regular": "regular", "promo": "promo", "акция": "promo"}


def _rows(filename: str, data: bytes):
    if len(data) > MAX_BYTES:
        raise InputError(f"{filename}: file exceeds size limit")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        try:
            text = data.decode("utf-8-sig")
            sample = text[:8192]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;")
                delimiter = dialect.delimiter
            except csv.Error:
                delimiter = ";" if sample.count(";") > sample.count(",") else ","
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
            rows = []
            for row in reader:
                if len(rows) >= MAX_ROWS + 1 or len(row) > MAX_COLUMNS:
                    raise InputError(f"{filename}: row or column limit exceeded")
                rows.append((reader.line_num, row))
            return rows
        except (UnicodeDecodeError, csv.Error) as exc:
            raise InputError(f"{filename}: invalid UTF-8 CSV: {exc}") from exc
    if suffix != ".xlsx":
        raise InputError(f"{filename}: expected CSV or XLSX")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(item.file_size for item in entries) > MAX_UNCOMPRESSED:
                raise InputError(f"{filename}: workbook exceeds expanded size limit")
        workbook = load_workbook(
            io.BytesIO(data), read_only=True, data_only=False, keep_links=False
        )
        try:
            for sheet in workbook.worksheets:
                if sheet.sheet_state != "visible":
                    continue
                rows = []
                for number, cells in enumerate(sheet.iter_rows(), 1):
                    if number > MAX_ROWS + 1 or len(cells) > MAX_COLUMNS:
                        raise InputError(f"{filename}: row or column limit exceeded")
                    if any(cell.data_type == "f" for cell in cells):
                        raise InputError(f"{filename}: formulas are not supported")
                    rows.append((number, [cell.value for cell in cells]))
                if any(any(v is not None and str(v).strip() for v in row) for _, row in rows):
                    return rows
            raise InputError(f"{filename}: no data sheet")
        finally:
            workbook.close()
    except InputError:
        raise
    except Exception as exc:
        raise InputError(f"{filename}: invalid XLSX workbook") from exc


def _string(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize_identifier(value, field: str, *, participant: bool = False) -> str:
    cleaned = _string(value)
    if not cleaned:
        raise ValueError("Required value is missing")
    if (
        len(cleaned) > 255
        or cleaned.casefold() in PLACEHOLDERS
        or isinstance(value, bool)
        or IDENTIFIER_FORMAT.fullmatch(cleaned) is None
        or (cleaned.isdecimal() and not cleaned.strip("0"))
    ):
        raise ValueError("Expected a valid identifier")
    if participant and field in PARTICIPANT_CODES:
        canonical = cleaned.lstrip("0")
        if canonical not in PARTICIPANT_CODES[field]:
            raise ValueError("Identifier is outside the participant catalog")
        return canonical
    return cleaned


def _money(value):
    try:
        number = Decimal(_string(value).replace(",", "."))
        if (
            not number.is_finite()
            or number < 0
            or number >= Decimal("1e16")
            or number != number.quantize(Decimal("0.01"))
        ):
            raise ValueError
        return number.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ValueError("Expected a non-negative price fitting NUMERIC(18, 2)") from None


def _date(value, tz):
    if isinstance(value, datetime):
        result = value
    else:
        text = _string(value)
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            result = None
            for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
                try:
                    result = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    pass
            if result is None:
                raise ValueError("Expected a valid date and time") from None
    if result.tzinfo is None:
        result = result.replace(tzinfo=tz)
    return result.astimezone(UTC)


def parse_sources(
    sources: Mapping[str, tuple[str, bytes]],
    timezone: str = "Europe/Moscow",
    *,
    part_id: str = "",
    complaint_marks: Mapping[int, str] | None = None,
    period: ObservationPeriod | None = None,
    participant: bool = False,
) -> Dataset:
    if set(sources) != set(HEADERS):
        raise InputError("Exactly labels, cash_prices and complaints sources are required")
    tables = {}
    for name in HEADERS:
        filename, content = sources[name]
        tables[name] = _rows(filename, content)
    return parse_tables(
        tables,
        timezone,
        part_id=part_id,
        complaint_marks=complaint_marks,
        period=period,
        participant=participant,
    )


def parse_tables(
    tables: Mapping[str, list[tuple[int, list]]],
    timezone: str = "Europe/Moscow",
    *,
    part_id: str = "",
    complaint_marks: Mapping[int, str] | None = None,
    period: ObservationPeriod | None = None,
    participant: bool = False,
) -> Dataset:
    """Validate already split rows. `tables` maps a source name to `(line, cells)`."""
    if set(tables) != set(HEADERS):
        raise InputError("Exactly labels, cash_prices and complaints sources are required")
    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise InputError(f"Unknown timezone: {timezone}") from exc
    dataset = Dataset(part_id=part_id)
    for name, headers in HEADERS.items():
        _ingest(dataset, name, headers, tables[name], tz, complaint_marks, period, participant)
    return dataset


def parse_part_files(
    files: Mapping[str, Path],
    timezone: str = "Europe/Moscow",
    *,
    part_id: str = "",
    complaint_marks: Mapping[int, str] | None = None,
    period: ObservationPeriod | None = None,
    participant: bool = False,
) -> Dataset:
    """Read one manifest part from CSV paths. An omitted source contains no rows."""
    tables = {
        name: _csv_table(files[name]) if name in files else [(1, list(columns))]
        for name, columns in HEADERS.items()
    }
    return parse_tables(
        tables,
        timezone,
        part_id=part_id,
        complaint_marks=complaint_marks,
        period=period,
        participant=participant,
    )


def _csv_table(path: Path) -> list[tuple[int, list]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle, delimiter=",", strict=True)
            rows = []
            for row in reader:
                if len(row) > MAX_COLUMNS:
                    raise InputError(f"{path.name}: row or column limit exceeded")
                rows.append((reader.line_num, row))
            return rows
    except InputError:
        raise
    except (UnicodeDecodeError, csv.Error, OSError) as exc:
        raise InputError(f"{path.name}: invalid UTF-8 CSV: {exc}") from exc


def remember_price_block(dataset: Dataset, pair: tuple[str, str], event: PriceBlockEvent) -> None:
    dataset.price_blocks.setdefault(pair, []).append(event)
    dataset.blocked_positions.add(pair)
    if event.reason == "invalid":
        dataset.blocked_invalid.add(pair)
    else:
        dataset.blocked_conflict.add(pair)
    if event.occurred_at is not None:
        dataset.block_times.setdefault(pair, []).append(event.occurred_at)


def _record_complaint_mark(dataset, number, code, case_id, conflicting_cases) -> None:
    message = (
        "Identical duplicate skipped"
        if code == "duplicate"
        else "Conflicting records share an identity"
    )
    dataset.issues.append(Issue("complaints", number, "", code, message, dataset.part_id))
    if code == "conflict":
        conflicting_cases.add(case_id)


def _outside_period(dataset, name, number, field) -> None:
    dataset.issues.append(
        Issue(
            name,
            number,
            field,
            "outside_observation_period",
            "Date outside the observation period",
            dataset.part_id,
        )
    )


def _ingest(dataset, name, headers, rows, tz, complaint_marks, period, participant) -> None:
    nonempty = [(number, row) for number, row in rows if any(_string(value) for value in row)]
    if not nonempty:
        raise InputError(f"{name}: missing headers")
    _, header = nonempty[0]
    names = [_string(value) for value in header]
    if len(names) != len(set(names)) or not set(headers).issubset(names):
        raise InputError(f"{name}: missing or duplicate required headers")
    indexes = {key: names.index(key) for key in headers}
    seen = {}
    conflicting_cases = set()
    time_field = PRIMARY_TIMES[name]
    for number, values in nonempty[1:]:
        raw = {
            key: values[index] if index < len(values) else None for key, index in indexes.items()
        }
        mark = complaint_marks.get(number) if name == "complaints" and complaint_marks else None
        parsed = {}
        invalid = False
        for key in headers:
            value = raw[key]
            try:
                if key == "printed_at" and not _string(value):
                    parsed[key] = None
                elif not _string(value):
                    raise ValueError("Required value is missing")
                elif key in IDENTIFIER_FIELDS:
                    parsed[key] = normalize_identifier(value, key, participant=participant)
                elif key in ("price_label", "cash_price"):
                    parsed[key] = _money(value)
                elif key in ("changed_at", "printed_at", "active_from", "complaint_time"):
                    parsed[key] = _date(value, tz)
                else:
                    cleaned = _string(value)
                    if key != "text" and cleaned.casefold() in PLACEHOLDERS:
                        raise ValueError("Required value is missing")
                    if participant and key == "label_type":
                        cleaned = PARTICIPANT_LABEL_TYPES.get(cleaned.casefold())
                        if cleaned is None:
                            raise ValueError("Expected a regular or promotional label type")
                    maximum = 32767 if key == "text" else 128 if key == "label_type" else 255
                    if "\x00" in cleaned or len(cleaned) > maximum:
                        raise ValueError(f"Expected text up to {maximum} characters without NUL")
                    parsed[key] = cleaned
            except (ValueError, OverflowError) as exc:
                code = "invalid_identifier" if key in IDENTIFIER_FIELDS and _string(value) else "invalid_value"
                dataset.issues.append(
                    Issue(name, number, key, code, str(exc), dataset.part_id)
                )
                if key == "printed_at":
                    parsed[key] = None
                else:
                    invalid = True
        if period is not None:
            primary_time = parsed.get(time_field)
            if primary_time is not None and not period.contains(primary_time, tz):
                _outside_period(dataset, name, number, time_field)
                continue
            print_time = parsed.get("printed_at")
            if print_time is not None and not period.contains(print_time, tz):
                _outside_period(dataset, name, number, "printed_at")
                parsed["printed_at"] = None
        pair = (parsed.get("store_id"), parsed.get("product_id"))
        if invalid:
            if name != "complaints" and all(pair):
                remember_price_block(
                    dataset,
                    pair,
                    PriceBlockEvent(
                        "invalid", parsed.get(time_field), name, number, dataset.part_id
                    ),
                )
            continue
        if mark is not None:
            _record_complaint_mark(dataset, number, mark, parsed["case_id"], conflicting_cases)
            continue
        cls = {"labels": LabelRow, "cash_prices": CashRow, "complaints": ComplaintRow}[name]
        row = cls(**parsed, row_number=number)
        identity = (
            (pair, parsed["changed_at"])
            if name == "labels"
            else (pair, parsed["active_from"])
            if name == "cash_prices"
            else parsed["case_id"]
        )
        payload = tuple(parsed[key] for key in headers)
        if identity in seen:
            if payload == seen[identity]:
                dataset.issues.append(
                    Issue(
                        name,
                        number,
                        "",
                        "duplicate",
                        "Identical duplicate skipped",
                        dataset.part_id,
                    )
                )
            else:
                dataset.issues.append(
                    Issue(
                        name,
                        number,
                        "",
                        "conflict",
                        "Conflicting records share an identity",
                        dataset.part_id,
                    )
                )
                if name != "complaints":
                    remember_price_block(
                        dataset,
                        pair,
                        PriceBlockEvent(
                            "conflict", parsed[time_field], name, number, dataset.part_id
                        ),
                    )
                else:
                    conflicting_cases.add(parsed["case_id"])
            continue
        seen[identity] = payload
        getattr(dataset, name).append(row)
    if conflicting_cases:
        dataset.complaints = [
            row for row in dataset.complaints if row.case_id not in conflicting_cases
        ]
