"""A repeated store–product pair updates one state row and does not abort the import."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, func, select

from price_control.analysis import Analysis
from price_control.inputs import CashRow, Dataset, LabelRow
from price_control.rules import merge_pair_snapshot
from price_control.service import _store_derived
from price_control.storage import Batch, Database, PairState

MOSCOW = ZoneInfo("Europe/Moscow")
AS_OF = datetime(2026, 4, 2, 12, tzinfo=MOSCOW)
TEST_URL = "postgresql+asyncpg://price:price_control_local@127.0.0.1:5432/price_control_test"


def _snapshot(**kwargs):
    base = {
        "store_id": "103",
        "product_id": "45002",
        "label_price": Decimal("119.99"),
        "cash_price": Decimal("139.99"),
        "kind": "discrepancy",
        "status": "open",
        "check_id": "priced",
        "part_id": "103-b00",
    }
    base.update(kwargs)
    return base


def test_priced_fragment_replaces_the_stored_state():
    stored = _snapshot()
    incoming = _snapshot(
        label_price=Decimal("130.00"),
        cash_price=Decimal("150.00"),
        kind="discrepancy",
        check_id="later",
        part_id="103-b03",
    )
    merged = merge_pair_snapshot(stored, incoming)
    assert merged["label_price"] == Decimal("130.00")
    assert merged["cash_price"] == Decimal("150.00")
    assert merged["check_id"] == "later"
    assert merged["part_id"] == "103-b03"


def test_fragment_without_prices_keeps_the_priced_state():
    stored = _snapshot()
    incoming = _snapshot(
        label_price=None,
        cash_price=None,
        kind="insufficient",
        check_id="complaint-only",
        part_id="audit",
        status="open",
    )
    merged = merge_pair_snapshot(stored, incoming)
    assert merged["label_price"] == Decimal("119.99")
    assert merged["cash_price"] == Decimal("139.99")
    assert merged["check_id"] == "priced"
    assert merged["part_id"] == "103-b00"
    assert merged["kind"] == "discrepancy"


def test_later_price_fills_a_missing_side_without_dropping_the_other():
    stored = _snapshot(cash_price=None, kind="insufficient", check_id="label-only")
    incoming = _snapshot(
        label_price=None,
        cash_price=Decimal("139.99"),
        kind="insufficient",
        check_id="cash-only",
        part_id="audit",
    )
    merged = merge_pair_snapshot(stored, incoming)
    assert merged["label_price"] == Decimal("119.99")
    assert merged["cash_price"] == Decimal("139.99")
    assert merged["kind"] == "discrepancy"
    assert merged["check_id"] == "label-only"
    assert merged["part_id"] == "103-b00"


def _label(price, moment):
    return LabelRow("103", "45002", Decimal(price), "regular", moment, moment, "журнал цен", 2)


def _cash(price, moment):
    return CashRow("103", "45002", Decimal(price), moment, "PL-103", 2)


def _check(check_id, moment, label, cash):
    return SimpleNamespace(
        id=check_id,
        store_id="103",
        product_id="45002",
        ended_at=None,
        started_at=moment,
        label_price=None if label is None else Decimal(label),
        cash_price=None if cash is None else Decimal(cash),
        reason_codes=(),
        status="open",
    )


async def _write(session, batch, part, labels, cash_rows, check):
    dataset = Dataset(labels=labels, cash_prices=cash_rows, part_id=part)
    result = Analysis(
        as_of=AS_OF,
        findings=[],
        promo_positions=set(),
        promo_mismatches=set(),
    )
    await _store_derived(session, batch, dataset, result, [check])


@pytest.fixture
async def pair_batch():
    engine = Database(TEST_URL)
    batch_id = None
    try:
        async with engine.sessions() as session:
            batch = Batch(
                fingerprint=f"pair-state-{uuid4().hex}",
                uploaded_at=datetime.now(UTC),
                as_of=AS_OF,
                print_delay_minutes=120,
                timezone="Europe/Moscow",
                counts={},
                metrics={},
                published=False,
            )
            session.add(batch)
            await session.flush()
            batch_id = batch.id
            yield session, batch
            await session.rollback()
    finally:
        if batch_id is not None:
            async with engine.sessions() as session:
                await session.execute(delete(Batch).where(Batch.id == batch_id))
                await session.commit()
        await engine.close()


async def test_repeated_pair_updates_one_database_row(pair_batch):
    session, batch = pair_batch
    first = uuid4()
    complaint = uuid4()
    later = uuid4()
    await _write(
        session,
        batch,
        "103-b00",
        [_label("119.99", datetime(2026, 4, 1, 7, 35, tzinfo=MOSCOW))],
        [_cash("139.99", datetime(2026, 4, 1, 7, tzinfo=MOSCOW))],
        _check(first, datetime(2026, 4, 1, 7, 35, tzinfo=MOSCOW), "119.99", "139.99"),
    )
    await _write(
        session,
        batch,
        "audit",
        [],
        [],
        _check(complaint, datetime(2026, 4, 3, 12, tzinfo=MOSCOW), None, None),
    )
    rows = list(
        await session.scalars(select(PairState).where(PairState.batch_id == batch.id))
    )
    assert len(rows) == 1
    assert rows[0].label_price == Decimal("119.99")
    assert rows[0].cash_price == Decimal("139.99")
    assert rows[0].check_id == first
    assert rows[0].part_id == "103-b00"
    await _write(
        session,
        batch,
        "103-b03",
        [_label("130.00", datetime(2026, 4, 2, 11, tzinfo=MOSCOW))],
        [_cash("150.00", datetime(2026, 4, 2, 11, tzinfo=MOSCOW))],
        _check(later, datetime(2026, 4, 2, 11, tzinfo=MOSCOW), "130.00", "150.00"),
    )
    count = await session.scalar(
        select(func.count()).select_from(PairState).where(PairState.batch_id == batch.id)
    )
    updated = await session.scalar(
        select(PairState).where(PairState.batch_id == batch.id, PairState.product_id == "45002")
    )
    assert count == 1
    assert updated.label_price == Decimal("130.00")
    assert updated.cash_price == Decimal("150.00")
    assert updated.check_id == later
    assert updated.part_id == "103-b03"
    assert updated.kind == "discrepancy"
