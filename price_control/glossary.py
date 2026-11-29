"""Russian labels for screens and the user-facing workbook.

Machine codes stay in the database, import files and REST payloads.
"""

from __future__ import annotations

LABEL_TYPES = {
    "regular": "Обычный",
    "promo": "Акционный",
    "promotion": "Акционный",
    "промо": "Акционный",
    "акция": "Акционный",
    "акционный": "Акционный",
    "акционная": "Акционный",
}

REASONS = {
    "price_difference": "Цены различаются",
    "label_missing": "Нет цены по данным о ценнике",
    "cash_price_missing": "Нет кассовой цены",
    "source_conflict": "Конфликт версий",
    "print_pending": "Нет отметки о печати",
    "print_late": "Печать позже срока",
    "print_time_invalid": "Некорректное время печати",
    "complaint": "Есть обращение",
    "repeated_complaints": "Повторные обращения",
}

STATUSES = {
    "open": "Открыта",
    "confirmed": "Подтверждена",
    "dismissed": "Отклонена",
    "resolved": "Устранена",
}

RISKS = {
    "high": "Высокий",
    "medium": "Средний",
    "low": "Низкий",
    "none": "Нет риска",
}

ISSUE_CODES = {
    "invalid_value": "Некорректное значение",
    "outside_observation_period": "Вне периода наблюдения",
    "invalid_identifier": "Некорректный идентификатор",
    "duplicate": "Точный дубль",
    "conflict": "Конфликт версий",
}

ISSUE_MESSAGES = {
    "Required value is missing": "Пропущено обязательное значение.",
    "Expected a non-negative price fitting NUMERIC(18, 2)": (
        "Нужна неотрицательная цена с точностью до копейки."
    ),
    "Expected a valid date and time": "Нужны корректные дата и время.",
    "Expected a valid identifier": "Укажите корректный идентификатор без дробной части и служебных значений.",
    "Identifier is outside the participant catalog": "Идентификатор отсутствует в справочнике набора участников.",
    "Expected a regular or promotional label type": "Укажите обычный или акционный тип ценника.",
    "Date outside the observation period": "Дата вне периода наблюдения.",
    "Identical duplicate skipped": "Строка повторяет уже учтённую запись и пропущена.",
    "Conflicting records share an identity": "Для одного ключа найдены разные значения.",
}

DIRECTIONS = {
    "cash_higher": "Касса дороже ценника",
    "cash_lower": "Касса дешевле ценника",
}

QUALITY_REASONS = {
    "comparable": "Сопоставимые цены",
    "missing_price": "Нет одной из цен",
    "conflict": "Конфликт версий",
    "invalid": "Некорректные исходные данные",
    "discrepancy": "Расхождение цен",
}


def label_type_text(code: str | None) -> str:
    """Show the Russian name and keep the original code for the analyst."""
    if code is None or str(code).strip() == "":
        return "—"
    original = str(code).strip()
    title = LABEL_TYPES.get(original.casefold())
    if title is None:
        return original
    return f"{title} ({original})"


def reason_text(code: str) -> str:
    return REASONS.get(code, code)


def status_text(code: str | None) -> str:
    if not code:
        return "—"
    return STATUSES.get(code, code)


def risk_text(code: str | None) -> str:
    if not code:
        return "—"
    return RISKS.get(code, code)


def issue_message(message: str) -> str:
    limit = _text_limit(message)
    if limit is not None:
        return f"Допустимо до {limit} знаков. Нулевые символы запрещены."
    return ISSUE_MESSAGES.get(message, message)


def issue_code_text(code: str) -> str:
    return ISSUE_CODES.get(code, code)


def direction_text(code: str) -> str:
    return DIRECTIONS.get(code, code)


def _text_limit(message: str) -> int | None:
    prefix = "Expected text up to "
    suffix = " characters without NUL"
    if message.startswith(prefix) and message.endswith(suffix):
        number = message[len(prefix) : -len(suffix)]
        if number.isdigit():
            return int(number)
    return None
