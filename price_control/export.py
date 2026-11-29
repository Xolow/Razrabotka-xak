import csv
from datetime import datetime
from decimal import Decimal
from io import BytesIO, StringIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openpyxl import Workbook
from sqlalchemy import String, cast, or_, select

from .glossary import issue_code_text, issue_message, reason_text, risk_text, status_text
from .schemas import CheckResult, ImportIssueResult, Summary
from .storage import Check


def append(sheet, values) -> None:
    prepared = (
        value.isoformat()
        if isinstance(value, datetime)
        else format(value, "f")
        if isinstance(value, Decimal)
        else value
        for value in values
    )
    sheet.append(list(prepared))
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def _local(value: datetime | None, timezone: str):
    if value is None:
        return None
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    moment = value if value.tzinfo is not None else value.replace(tzinfo=zone)
    return moment.astimezone(zone).strftime("%d.%m.%Y %H:%M:%S")


def workbook(
    checks: list[CheckResult],
    summary: Summary,
    issues: list[ImportIssueResult],
    timezone: str = "Europe/Moscow",
    compact: bool = False,
) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Проверки"
    append(
        sheet,
        [
            "Магазин",
            "Товар",
            "Начало",
            "Конец",
            "Риск",
            "Цена ценника",
            "Цена кассы",
            "Касса минус ценник",
            "Причины",
            "Обращения",
            "Рекомендация",
            "Статус",
            "ID проверки",
        ],
    )
    if compact:
        append(
            sheet,
            [
                "Сводка",
                "",
                None,
                None,
                "",
                None,
                None,
                None,
                "Полный построчный результат скачивается отдельным CSV.",
                "",
                "",
                "",
                "",
            ],
        )
    for item in checks:
        append(
            sheet,
            [
                item.store_id,
                item.product_id,
                _local(item.started_at, timezone),
                _local(item.ended_at, timezone),
                risk_text(item.risk),
                item.label_price,
                item.cash_price,
                item.cash_minus_label,
                ", ".join(reason_text(code) for code in item.reason_codes),
                ", ".join(item.complaint_ids),
                item.recommendation,
                status_text(item.status),
                str(item.id),
            ],
        )

    sheet = book.create_sheet("Магазины")
    append(
        sheet,
        [
            "Магазин",
            "Риск",
            "Потенциальные расхождения",
            "Задания",
            "Жалобы",
            "Ценовые расхождения: доля подтверждённых",
            "Среднее время устранения, мин.",
            "Промо с расхождениями (доля)",
        ],
    )
    for store in summary.stores:
        append(
            sheet,
            [
                store.store_id,
                risk_text(store.risk),
                store.potential_discrepancies,
                store.checks,
                store.price_complaints,
                store.price_confirmed_share,
                store.price_average_resolution_minutes,
                store.promo_discrepancy_share,
            ],
        )

    sheet = book.create_sheet("Общая сводка")
    append(sheet, ["Показатель", "Значение"])
    fields = {
        "Дата среза": _local(summary.as_of, timezone),
        "Потенциальные расхождения": summary.potential_discrepancies,
        "Задания": summary.checks,
        "Ценовые расхождения: доля подтверждённых": summary.price_confirmed_share,
        "Среднее время устранения, мин.": summary.price_average_resolution_minutes,
        "Жалобы по цене": summary.price_complaints,
        "Сопоставимые промопозиции": summary.comparable_promo_positions,
        "Промопозиции с расхождениями (доля)": summary.promo_discrepancy_share,
    }
    for label, value in fields.items():
        append(sheet, [label, value])

    sheet = book.create_sheet("Ошибки импорта")
    append(sheet, ["Таблица", "Часть", "Строка", "Поле", "Код", "Описание"])
    for issue in issues:
        append(
            sheet,
            [
                issue.source,
                issue.part_id or "",
                issue.row_number,
                issue.field,
                issue_code_text(issue.code),
                issue_message(issue.message),
            ],
        )

    for sheet in book.worksheets:
        sheet.freeze_panes = "D2" if sheet.title == "Проверки" else "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for header in sheet[1]:
            sheet.column_dimensions[header.column_letter].width = min(
                45, max(13, len(str(header.value)) + 3)
            )
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


async def stream_checks(session, batch, **filters):
    """Stream a filtered inspection list. One CSV, not a workbook of every row."""
    header = [
        "Магазин",
        "Товар",
        "Начало",
        "Конец",
        "Риск",
        "Цена по данным о ценнике",
        "Касса",
        "Разница",
        "Причины",
        "Обращения",
        "Рекомендация",
        "Статус",
        "ID проверки",
    ]
    yield _csv_line(header)
    statement = select(Check).where(Check.batch_id == batch.id)
    for column, value in (
        (Check.store_id, filters.get("store_id")),
        (Check.product_id, filters.get("product_id")),
        (Check.risk, filters.get("risk")),
        (Check.status, filters.get("status")),
    ):
        if value:
            statement = statement.where(column == value)
    current = filters.get("current")
    if current is True:
        statement = statement.where(Check.ended_at.is_(None))
    elif current is False:
        statement = statement.where(Check.ended_at.is_not(None))
    day = filters.get("day")
    if day:
        from datetime import datetime, time, timedelta
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(batch.timezone)
        start = datetime.combine(datetime.strptime(day, "%Y-%m-%d").date(), time.min, tzinfo=zone)
        statement = statement.where(
            Check.started_at < start + timedelta(days=1),
            or_(Check.ended_at.is_(None), Check.ended_at > start),
            cast(Check.reason_codes, String).contains("price_difference"),
        )
    statement = statement.order_by(Check.store_id, Check.product_id, Check.started_at, Check.id)
    result = await session.stream(statement)
    async for row in result.scalars():
        difference = None
        if row.label_price is not None and row.cash_price is not None:
            difference = row.cash_price - row.label_price
        yield _csv_line(
            [
                row.store_id,
                row.product_id,
                _local(row.started_at, batch.timezone) or "",
                _local(row.ended_at, batch.timezone) or "",
                risk_text(row.risk),
                "" if row.label_price is None else format(row.label_price, "f"),
                "" if row.cash_price is None else format(row.cash_price, "f"),
                "" if difference is None else format(difference, "f"),
                ", ".join(reason_text(code) for code in (row.reason_codes or [])),
                ", ".join(row.complaint_ids or []),
                row.recommendation,
                status_text(row.status),
                str(row.id),
            ]
        )


def _csv_line(values) -> bytes:
    buffer = StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(values)
    return buffer.getvalue().encode("utf-8")
