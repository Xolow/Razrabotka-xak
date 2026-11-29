"""History slice: inclusive cutoff, print states and unchanged inputs."""

from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from price_control.inputs import parse_sources
from price_control.replay import ReplayQueryError, parse_replay_moment, replay_slice

ROOT = Path(__file__).parent / "fixtures"
MOSCOW = ZoneInfo("Europe/Moscow")
EVENING = datetime.fromisoformat("2026-04-01T21:00:00+03:00")
MORNING = datetime.fromisoformat("2026-04-02T10:00:00+03:00")


def _sources(folder: Path):
    return {
        "labels": ("labels.csv", (ROOT / "case_min" / "labels.csv").read_bytes()),
        "cash_prices": ("cash_prices.csv", (folder / "cash_prices.csv").read_bytes()),
        "complaints": ("complaints.csv", (ROOT / "case_min" / "complaints.csv").read_bytes()),
    }


def _stored(row) -> dict:
    payload = {}
    for key, value in row.__dict__.items():
        if isinstance(value, Decimal):
            payload[key] = format(value, "f")
        elif isinstance(value, datetime):
            payload[key] = value.isoformat()
        else:
            payload[key] = value
    return payload


def _view(dataset, moment, blocks=None):
    return replay_slice(
        labels=[_stored(row) for row in dataset.labels],
        cash_rows=[_stored(row) for row in dataset.cash_prices],
        complaints=[_stored(row) for row in dataset.complaints],
        block_events=blocks
        if blocks is not None
        else [
            {
                "reason": event.reason,
                "occurred_at": event.occurred_at,
                "source": event.source,
                "row_number": event.row_number,
                "part_id": event.part_id,
            }
            for events in dataset.price_blocks.values()
            for event in events
            if event.reason
        ],
        as_of=moment,
        batch_as_of=MORNING,
        print_delay_minutes=120,
        store_id="103",
        product_id="45002",
    )


def test_case_pair_evening_and_morning_share_one_batch():
    dataset = parse_sources(_sources(ROOT / "case_min"), "Europe/Moscow")
    evening = _view(dataset, EVENING)
    morning = _view(dataset, MORNING)
    assert evening["comparison_state"] == morning["comparison_state"] == "mismatch"
    assert evening["label_price"] == morning["label_price"] == Decimal("119.99")
    assert evening["cash_price"] == morning["cash_price"] == Decimal("139.99")
    assert evening["cash_minus_label"] == morning["cash_minus_label"] == Decimal("20.00")
    assert evening["print_state"] == "overdue"
    assert "print_pending" in evening["reason_codes"]
    assert morning["print_state"] == "printed_late"
    assert "print_late" in morning["reason_codes"]
    assert morning["label_printed_at"] is not None
    complaint = next(event for event in evening["events"] if event["kind"] == "complaint")
    local = complaint["occurred_at"].astimezone(MOSCOW)
    assert (local.hour, local.minute) == (19, 20)
    assert "printed" not in {event["kind"] for event in evening["events"]}
    assert "printed" in {event["kind"] for event in morning["events"]}
    assert evening["range_start"] == morning["range_start"]
    assert evening["range_end"] == morning["range_end"] == MORNING.astimezone(evening["range_end"].tzinfo)
    assert evening["legacy_block_without_timestamp"] is False


def test_same_instant_in_z_and_offset_matches():
    dataset = parse_sources(_sources(ROOT / "case_min"), "Europe/Moscow")
    zulu = _view(dataset, datetime.fromisoformat("2026-04-01T18:00:00Z"))
    offset = _view(dataset, EVENING)
    assert zulu == offset


def test_future_conflict_print_and_complaint_stay_hidden():
    from price_control.inputs import HEADERS

    bodies = {
        "labels": "S,P,100.00,regular,2026-04-01T10:00:00Z,2026-04-01T20:00:00Z,L\n",
        "cash_prices": (
            "S,P,110.00,2026-04-01T10:00:00Z,C\n"
            "S,P,100.00,2026-04-01T20:00:00Z,C\n"
            "S,P,120.00,2026-04-01T20:00:00Z,C\n"
        ),
        "complaints": "C-later,S,P,2026-04-01T20:00:00Z,позже\n",
    }
    dataset = parse_sources(
        {
            name: (f"{name}.csv", (",".join(columns) + "\n" + bodies[name]).encode())
            for name, columns in HEADERS.items()
        },
        "UTC",
    )
    noon = datetime.fromisoformat("2026-04-01T12:00:00Z")
    later = datetime.fromisoformat("2026-04-01T20:00:00Z")
    early = replay_slice(
        labels=[_stored(row) for row in dataset.labels],
        cash_rows=[_stored(row) for row in dataset.cash_prices],
        complaints=[_stored(row) for row in dataset.complaints],
        block_events=[
            {
                "reason": event.reason,
                "occurred_at": event.occurred_at,
                "source": event.source,
                "row_number": event.row_number,
            }
            for events in dataset.price_blocks.values()
            for event in events
        ],
        as_of=noon,
        batch_as_of=later,
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    blocked = replay_slice(
        labels=[_stored(row) for row in dataset.labels],
        cash_rows=[_stored(row) for row in dataset.cash_prices],
        complaints=[_stored(row) for row in dataset.complaints],
        block_events=[
            {
                "reason": event.reason,
                "occurred_at": event.occurred_at,
                "source": event.source,
                "row_number": event.row_number,
            }
            for events in dataset.price_blocks.values()
            for event in events
        ],
        as_of=later,
        batch_as_of=later,
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    assert early["comparison_state"] == "mismatch"
    assert early["label_price"] == Decimal("100.00")
    assert early["cash_price"] == Decimal("110.00")
    assert early["cash_minus_label"] == Decimal("10.00")
    assert "complaint" not in {event["kind"] for event in early["events"]}
    assert "printed" not in {event["kind"] for event in early["events"]}
    assert blocked["comparison_state"] == "blocked"
    assert blocked["label_price"] is blocked["cash_price"] is blocked["cash_minus_label"] is None
    assert "source_conflict" in blocked["reason_codes"]
    assert early["range_start"] == blocked["range_start"]
    assert early["range_end"] == blocked["range_end"]


def test_empty_slice_and_single_price():
    labels = [
        {
            "store_id": "S",
            "product_id": "P",
            "price_label": "50.00",
            "label_type": "regular",
            "changed_at": "2026-04-01T10:00:00Z",
            "printed_at": "2026-04-01T10:10:00Z",
            "source": "L",
            "row_number": 2,
        }
    ]
    before = replay_slice(
        labels=labels,
        cash_rows=[],
        complaints=[],
        block_events=[],
        as_of=datetime.fromisoformat("2026-04-01T09:00:00Z"),
        batch_as_of=datetime.fromisoformat("2026-04-01T12:00:00Z"),
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    one = replay_slice(
        labels=labels,
        cash_rows=[],
        complaints=[],
        block_events=[],
        as_of=datetime.fromisoformat("2026-04-01T10:30:00Z"),
        batch_as_of=datetime.fromisoformat("2026-04-01T12:00:00Z"),
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    assert before["comparison_state"] == "no_data"
    assert before["events"] == []
    assert before["label_price"] is before["cash_price"] is before["risk"] is None
    assert before["print_state"] == "unavailable"
    assert one["comparison_state"] == "missing_price"
    assert one["label_price"] == Decimal("50.00")
    assert one["cash_price"] is one["cash_minus_label"] is None
    assert "cash_price_missing" in one["reason_codes"]


def test_print_deadline_is_on_time_and_states_move_forward():
    changed = datetime.fromisoformat("2026-04-01T10:00:00Z")
    delay = timedelta(minutes=120)
    late_print = changed + delay + timedelta(hours=1)
    labels = [
        {
            "store_id": "S",
            "product_id": "P",
            "price_label": "10.00",
            "label_type": "regular",
            "changed_at": changed.isoformat(),
            "printed_at": late_print.isoformat(),
            "source": "L",
            "row_number": 2,
        }
    ]
    cash_rows = [
        {
            "store_id": "S",
            "product_id": "P",
            "cash_price": "10.00",
            "active_from": changed.isoformat(),
            "source_price_list": "PL",
            "row_number": 2,
        }
    ]
    batch_as_of = late_print

    def at(moment):
        return replay_slice(
            labels=labels,
            cash_rows=cash_rows,
            complaints=[],
            block_events=[],
            as_of=moment,
            batch_as_of=batch_as_of,
            print_delay_minutes=120,
            store_id="S",
            product_id="P",
        )

    waiting = at(changed + delay - timedelta(seconds=1))
    overdue = at(changed + delay)
    late = at(late_print)
    assert waiting["print_state"] == "waiting"
    assert "print_pending" not in waiting["reason_codes"]
    assert overdue["print_state"] == "overdue"
    assert "print_pending" in overdue["reason_codes"]
    assert late["print_state"] == "printed_late"
    assert late["label_printed_at"] == late_print
    assert waiting["comparison_state"] == overdue["comparison_state"] == "matched"
    assert waiting["risk"] is None or "print_pending" not in waiting["reason_codes"]

    on_time_labels = [dict(labels[0], printed_at=(changed + delay).isoformat())]
    on_time = replay_slice(
        labels=on_time_labels,
        cash_rows=cash_rows,
        complaints=[],
        block_events=[],
        as_of=changed + delay,
        batch_as_of=changed + delay,
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    assert on_time["print_state"] == "printed_on_time"
    assert "print_late" not in on_time["reason_codes"]
    assert "print_pending" not in on_time["reason_codes"]
    assert on_time["label_printed_at"] == changed + delay


def test_legacy_undated_block_is_conservative_and_inputs_stay_put():
    labels = [
        {
            "store_id": "S",
            "product_id": "P",
            "price_label": "10.00",
            "label_type": "regular",
            "changed_at": "2026-04-01T10:00:00Z",
            "printed_at": "2026-04-01T10:05:00Z",
            "source": "L",
            "row_number": 2,
        }
    ]
    blocks = [{"reason": "conflict", "occurred_at": None, "source": "cash_prices", "row_number": 3}]
    snapshot = deepcopy(labels)
    viewed = replay_slice(
        labels=labels,
        cash_rows=[],
        complaints=[],
        block_events=blocks,
        as_of=datetime.fromisoformat("2026-04-01T08:00:00Z"),
        batch_as_of=datetime.fromisoformat("2026-04-01T12:00:00Z"),
        print_delay_minutes=120,
        store_id="S",
        product_id="P",
    )
    assert labels == snapshot
    assert viewed["legacy_block_without_timestamp"] is True
    assert viewed["comparison_state"] == "blocked"
    assert viewed["print_state"] == "unavailable"
    assert viewed["risk"] == "medium"


def test_replay_moment_rejects_naive_invalid_and_future_values():
    limit = datetime.fromisoformat("2026-04-02T07:00:00Z")
    assert parse_replay_moment(None, limit) == limit
    assert parse_replay_moment("  ", limit) == limit
    assert parse_replay_moment("2026-04-01T21:00:00+03:00", limit) == datetime.fromisoformat(
        "2026-04-01T18:00:00Z"
    )
    with pytest.raises(ReplayQueryError):
        parse_replay_moment("2026-04-01 21:00", limit)
    with pytest.raises(ReplayQueryError):
        parse_replay_moment("2026-04-01T21:00:00", limit)
    with pytest.raises(ReplayQueryError):
        parse_replay_moment("2026-04-02T10:00:01+03:00", limit)
    assert parse_replay_moment("2026-04-02T10:00:00+03:00", limit) == limit
