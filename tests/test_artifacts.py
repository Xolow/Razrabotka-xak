from datetime import UTC, datetime
from decimal import Decimal

from price_control.artifacts import dump_money, dump_time, load_money, load_time


def test_money_and_time_keep_scale_and_microseconds():
    assert dump_money(Decimal("20.00")) == "20.00"
    assert load_money("20.00") == Decimal("20.00")
    moment = datetime(2026, 4, 1, 7, 35, 0, 123456, tzinfo=UTC)
    assert dump_time(moment) == "2026-04-01T07:35:00.123456+00:00"
    assert load_time(dump_time(moment)) == moment
