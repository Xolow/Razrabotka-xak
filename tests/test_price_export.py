from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from price_control.export import workbook
from price_control.schemas import StoreMeasures, Summary


def test_workbook_uses_price_only_metrics_for_company_and_store():
    values = {
        "potential_discrepancies": 1,
        "checks": 3,
        "checked_with_outcome": 3,
        "confirmed_checks": 2,
        "confirmed_share": 2 / 3,
        "resolved_checks": 2,
        "average_resolution_minutes": 35,
        "price_complaints": 0,
        "comparable_promo_positions": 0,
        "promo_positions_with_discrepancies": 0,
        "promo_discrepancy_share": None,
        "price_confirmed_share": 1,
        "price_average_resolution_minutes": 10,
    }
    summary = Summary(
        batch_id=uuid4(),
        as_of=datetime(2026, 4, 1, tzinfo=UTC),
        stores=[StoreMeasures(store_id="103", risk="high", open_checks_by_risk={}, **values)],
        **values,
    )
    for compact in (False, True):
        book = load_workbook(BytesIO(workbook([], summary, [], compact=compact)), read_only=True)
        try:
            totals = dict(list(book["Общая сводка"].values)[1:])
            _, store = list(book["Магазины"].values)
            assert totals["Ценовые расхождения: доля подтверждённых"] == store[5] == 1
            assert totals["Среднее время устранения, мин."] == store[6] == 10
        finally:
            book.close()
