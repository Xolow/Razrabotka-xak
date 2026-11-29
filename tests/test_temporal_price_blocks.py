from datetime import UTC, datetime

from price_control.analysis import analyze
from price_control.artifacts import dump_dataset, load_dataset
from price_control.inputs import HEADERS, parse_sources
from price_control.rules import quality_pairs_at, quality_snapshot


def moment(hour):
    return datetime(2026, 4, 1, hour, tzinfo=UTC)


def dataset(*, labels="", cash_prices=""):
    bodies = {"labels": labels, "cash_prices": cash_prices, "complaints": ""}
    sources = {
        name: (f"{name}.csv", (",".join(columns) + "\n" + bodies[name]).encode())
        for name, columns in HEADERS.items()
    }
    return parse_sources(sources, timezone="UTC")


def test_future_conflict_activates_at_its_timestamp_after_artifact_round_trip():
    data = dataset(
        labels="S,P,100,promo,2026-04-01T10:00:00Z,2026-04-01T10:00:00Z,L\n",
        cash_prices=(
            "S,P,110,2026-04-01T10:00:00Z,C\n"
            "S,P,100,2026-04-01T20:00:00Z,C\n"
            "S,P,120,2026-04-01T20:00:00Z,C\n"
        ),
    )
    normalized = load_dataset(dump_dataset(data))

    for observations in (data, normalized):
        earlier = analyze(observations, as_of=moment(12))
        [mismatch] = earlier.findings
        assert mismatch.reason_codes == ("price_difference",)
        assert mismatch.ended_at is None
        assert earlier.promo_positions == earlier.promo_mismatches == {("S", "P")}

        later = analyze(observations, as_of=moment(20))
        mismatch, conflict = later.findings
        assert mismatch.reason_codes == ("price_difference",)
        assert mismatch.ended_at == conflict.started_at == moment(20)
        assert conflict.reason_codes == ("source_conflict",)
        assert conflict.label_price is conflict.cash_price is None
        assert conflict.ended_at is None


def test_quality_classifies_future_conflict_only_on_and_after_its_timestamp():
    data = dataset(
        labels="S,P,100,regular,2026-04-01T10:00:00Z,2026-04-01T10:00:00Z,L\n",
        cash_prices=(
            "S,P,110,2026-04-01T10:00:00Z,C\n"
            "S,P,100,2026-04-01T20:00:00Z,C\n"
            "S,P,120,2026-04-01T20:00:00Z,C\n"
        ),
    )

    def quality(hour):
        cutoff = moment(hour)
        [position] = quality_pairs_at(
            data.labels,
            data.cash_prices,
            data.complaints,
            invalid_pairs=data.blocked_invalid,
            conflict_pairs=data.blocked_conflict,
            block_times=data.block_times,
            price_blocks=data.price_blocks,
            timezone="UTC",
            as_of=cutoff,
            store_id="S",
            day=cutoff.date(),
        )
        return position

    early = quality(12)
    assert early["primary"] == "comparable"
    assert early["block_events"] == []
    late = quality(20)
    assert late["primary"] == "conflict"
    assert late["block_events"] == [
        {
            "source": "cash_prices",
            "row_number": 4,
            "occurred_at": moment(20),
            "reason": "conflict",
            "part_id": "",
        }
    ]


def test_dated_invalid_price_with_no_accepted_row_creates_check_at_observation_time():
    data = dataset(labels="S,P,not-a-price,regular,2026-04-01T20:00:00Z,,L\n")

    assert not analyze(data, as_of=moment(12)).findings
    default = analyze(data)
    assert default.as_of == moment(20)
    [conflict] = default.findings
    assert conflict.started_at == moment(20)
    assert conflict.reason_codes == ("source_conflict",)

    [cell] = quality_snapshot(
        data.labels,
        data.cash_prices,
        data.complaints,
        invalid_pairs=data.blocked_invalid,
        conflict_pairs=data.blocked_conflict,
        price_blocks=data.price_blocks,
        timezone="UTC",
        as_of=moment(20),
    )
    assert (cell["observed"], cell["comparable"], cell["invalid"]) == (1, 0, 1)


def test_undated_price_problem_remains_conservative_with_a_dated_conflict():
    data = dataset(
        labels=(
            "S,P,100,regular,2026-04-01T10:00:00Z,2026-04-01T10:00:00Z,L\n"
            "S,P,100,regular,unknown-time,,L\n"
        ),
        cash_prices=(
            "S,P,110,2026-04-01T10:00:00Z,C\n"
            "S,P,100,2026-04-01T20:00:00Z,C\n"
            "S,P,120,2026-04-01T20:00:00Z,C\n"
        ),
    )
    [finding] = analyze(data, as_of=moment(12)).findings
    assert finding.reason_codes == ("source_conflict",)

    [position] = quality_pairs_at(
        data.labels,
        data.cash_prices,
        data.complaints,
        invalid_pairs=data.blocked_invalid,
        conflict_pairs=data.blocked_conflict,
        price_blocks=data.price_blocks,
        timezone="UTC",
        as_of=moment(12),
        store_id="S",
        day=moment(12).date(),
    )
    assert position["reasons"] == ["invalid"]
    [block] = position["block_events"]
    assert block["occurred_at"] is None
