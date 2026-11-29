"""Versioned JSON artifacts exchanged through the file volume."""

from __future__ import annotations

import json
from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal

from .analysis import Analysis, Finding
from .inputs import (
    CashRow,
    ComplaintRow,
    Dataset,
    Issue,
    LabelRow,
    PriceBlockEvent,
    remember_price_block,
)

DATASET_SCHEMA = "price-control.dataset.v1"
ANALYSIS_SCHEMA = "price-control.analysis.v1"
_MONEY = frozenset({"price_label", "cash_price", "label_price"})
_ROW_TIMES = frozenset({"changed_at", "printed_at", "active_from", "complaint_time"})
_FINDING_TIMES = frozenset(
    {"started_at", "ended_at", "label_changed_at", "printed_at", "cash_active_from"}
)


class ArtifactError(ValueError):
    pass


def dump_money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    quantized = value.quantize(Decimal("0.01"))
    if quantized != value:
        raise ArtifactError("Цена имеет больше двух знаков после запятой")
    return format(quantized, "f")


def load_money(value) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ArtifactError("Цена должна быть десятичной строкой")
    number = Decimal(value)
    if number != number.quantize(Decimal("0.01")):
        raise ArtifactError("Цена должна иметь два знака после запятой")
    return number.quantize(Decimal("0.01"))


def dump_time(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise ArtifactError("Время без часового пояса")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def load_time(value) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ArtifactError("Время должно быть строкой")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ArtifactError("Время без часового пояса")
    return parsed.astimezone(UTC)


def dump_dataset(dataset: Dataset) -> bytes:
    payload = {
        "schema_version": DATASET_SCHEMA,
        "labels": [_row(row) for row in dataset.labels],
        "cash_prices": [_row(row) for row in dataset.cash_prices],
        "complaints": [_row(row) for row in dataset.complaints],
        "blocked_positions": [
            {"store_id": store_id, "product_id": product_id}
            for store_id, product_id in sorted(dataset.blocked_positions)
        ],
        "price_blocks": [
            {
                "store_id": store_id,
                "product_id": product_id,
                "reason": block.reason,
                "occurred_at": dump_time(block.occurred_at),
                "source": block.source,
                "row_number": block.row_number,
                "part_id": block.part_id,
            }
            for (store_id, product_id), blocks in sorted(dataset.price_blocks.items())
            for block in blocks
        ],
        "issues": [
            {
                "source": issue.source,
                "row_number": issue.row_number,
                "field": issue.field,
                "code": issue.code,
                "message": issue.message,
            }
            for issue in dataset.issues
        ],
    }
    return _bytes(payload)


def load_dataset(data: bytes) -> Dataset:
    payload = _object(data, DATASET_SCHEMA)
    dataset = Dataset(
        labels=[_load_row(LabelRow, item) for item in _list(payload, "labels")],
        cash_prices=[_load_row(CashRow, item) for item in _list(payload, "cash_prices")],
        complaints=[_load_row(ComplaintRow, item) for item in _list(payload, "complaints")],
        issues=[_issue(item) for item in _list(payload, "issues")],
        blocked_positions={
            (item["store_id"], item["product_id"])
            for item in _list(payload, "blocked_positions")
            if isinstance(item, dict) and item.get("store_id") and item.get("product_id")
        },
    )
    if "price_blocks" in payload:
        for item in _list(payload, "price_blocks"):
            if (
                not isinstance(item, dict)
                or item.get("reason") not in ("invalid", "conflict")
                or item.get("source") not in ("labels", "cash_prices")
                or type(item.get("row_number")) is not int
                or not all(
                    isinstance(item.get(key), str) and item[key]
                    for key in ("store_id", "product_id")
                )
            ):
                raise ArtifactError("Повреждены сведения о блокировке ценовой пары")
            remember_price_block(
                dataset,
                (item["store_id"], item["product_id"]),
                PriceBlockEvent(
                    item["reason"],
                    load_time(item.get("occurred_at")),
                    item["source"],
                    item["row_number"],
                    str(item.get("part_id") or ""),
                ),
            )
    return dataset


def dump_analysis(
    result: Analysis, *, job_id: str, run_id: str, attempt: int
) -> bytes:
    payload = {
        "schema_version": ANALYSIS_SCHEMA,
        "job_id": job_id,
        "run_id": run_id,
        "attempt": attempt,
        "as_of": dump_time(result.as_of),
        "findings": [_finding(item) for item in result.findings],
        "promo_positions": _positions(result.promo_positions),
        "promo_mismatches": _positions(result.promo_mismatches),
    }
    return _bytes(payload)


def load_analysis(data: bytes, *, job_id: str, run_id: str, attempt: int) -> Analysis:
    payload = _object(data, ANALYSIS_SCHEMA)
    if payload.get("job_id") != job_id or payload.get("run_id") != run_id:
        raise ArtifactError("Идентификаторы результата не совпали")
    if payload.get("attempt") != attempt:
        raise ArtifactError("Номер попытки результата не совпал")
    findings = [_load_finding(item) for item in _list(payload, "findings")]
    return Analysis(
        as_of=load_time(payload.get("as_of")),
        findings=findings,
        promo_positions=_position_set(payload, "promo_positions"),
        promo_mismatches=_position_set(payload, "promo_mismatches"),
    )


def _bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _object(data: bytes, schema: str) -> dict:
    try:
        payload = json.loads(data)
    except json.JSONDecodeError as exc:
        raise ArtifactError("Артефакт не является JSON") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != schema:
        raise ArtifactError("Неподдерживаемая версия артефакта")
    return payload


def _list(payload: dict, name: str) -> list:
    value = payload.get(name)
    if not isinstance(value, list):
        raise ArtifactError(f"Поле {name} должно быть списком")
    return value


def _row(row) -> dict:
    payload = {}
    for field in fields(row):
        value = getattr(row, field.name)
        if isinstance(value, Decimal):
            payload[field.name] = dump_money(value)
        elif isinstance(value, datetime):
            payload[field.name] = dump_time(value)
        else:
            payload[field.name] = value
    return payload


def _load_row(cls, payload):
    if not isinstance(payload, dict):
        raise ArtifactError("Строка артефакта повреждена")
    values = {}
    for field in fields(cls):
        if field.name not in payload:
            raise ArtifactError("В строке артефакта не хватает поля")
        raw = payload[field.name]
        if field.name in _MONEY or field.type in ("Decimal", Decimal):
            values[field.name] = load_money(raw)
        elif field.name in _ROW_TIMES:
            values[field.name] = load_time(raw)
        else:
            values[field.name] = raw
    return cls(**values)


def _issue(payload) -> Issue:
    if not isinstance(payload, dict):
        raise ArtifactError("Запись ошибки повреждена")
    return Issue(
        source=str(payload.get("source") or ""),
        row_number=int(payload["row_number"]),
        field=str(payload.get("field") or ""),
        code=str(payload.get("code") or ""),
        message=str(payload.get("message") or ""),
    )


def _finding(item: Finding) -> dict:
    payload = {}
    for field in fields(item):
        value = getattr(item, field.name)
        if isinstance(value, Decimal):
            payload[field.name] = dump_money(value)
        elif isinstance(value, datetime):
            payload[field.name] = dump_time(value)
        elif isinstance(value, tuple):
            payload[field.name] = list(value)
        else:
            payload[field.name] = value
    return payload


def _load_finding(payload) -> Finding:
    if not isinstance(payload, dict):
        raise ArtifactError("Проверка в результате повреждена")
    values = {}
    for field in fields(Finding):
        if field.name not in payload:
            raise ArtifactError("В результате не хватает поля проверки")
        raw = payload[field.name]
        if field.name in _MONEY:
            values[field.name] = load_money(raw)
        elif field.name in _FINDING_TIMES:
            values[field.name] = load_time(raw)
        elif field.name in {"reason_codes", "complaint_ids"}:
            if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
                raise ArtifactError("Список причин повреждён")
            values[field.name] = tuple(raw)
        else:
            values[field.name] = raw
    return Finding(**values)


def _positions(values: set[tuple[str, str]]) -> list[dict[str, str]]:
    return [
        {"store_id": store_id, "product_id": product_id}
        for store_id, product_id in sorted(values)
    ]


def _position_set(payload: dict, name: str) -> set[tuple[str, str]]:
    result = set()
    for item in _list(payload, name):
        if not isinstance(item, dict):
            raise ArtifactError("Позиция в результате повреждена")
        result.add((str(item["store_id"]), str(item["product_id"])))
    return result
