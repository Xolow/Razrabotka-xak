from datetime import datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from .schemas import CheckResult, ImportIssueResult, Summary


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


def workbook(
    checks: list[CheckResult],
    summary: Summary,
    issues: list[ImportIssueResult],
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
    for item in checks:
        append(
            sheet,
            [
                item.store_id,
                item.product_id,
                item.started_at,
                item.ended_at,
                item.risk,
                item.label_price,
                item.cash_price,
                item.cash_minus_label,
                ", ".join(item.reason_codes),
                ", ".join(item.complaint_ids),
                item.recommendation,
                item.status,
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
            "Подтверждено (доля)",
            "Среднее время устранения, мин.",
            "Промо с расхождениями (доля)",
        ],
    )
    for store in summary.stores:
        append(
            sheet,
            [
                store.store_id,
                store.risk,
                store.potential_discrepancies,
                store.checks,
                store.price_complaints,
                store.confirmed_share,
                store.average_resolution_minutes,
                store.promo_discrepancy_share,
            ],
        )

    sheet = book.create_sheet("Общая сводка")
    append(sheet, ["Показатель", "Значение"])
    fields = {
        "Дата среза": summary.as_of,
        "Потенциальные расхождения": summary.potential_discrepancies,
        "Задания": summary.checks,
        "Подтверждённые проверки (доля)": summary.confirmed_share,
        "Среднее время устранения, мин.": summary.average_resolution_minutes,
        "Жалобы по цене": summary.price_complaints,
        "Сопоставимые промопозиции": summary.comparable_promo_positions,
        "Промопозиции с расхождениями (доля)": summary.promo_discrepancy_share,
    }
    for label, value in fields.items():
        append(sheet, [label, value])

    sheet = book.create_sheet("Ошибки импорта")
    append(sheet, ["Таблица", "Строка", "Поле", "Код", "Описание"])
    for issue in issues:
        append(sheet, [issue.source, issue.row_number, issue.field, issue.code, issue.message])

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
