import csv
import io
import json
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from sqlalchemy import (
    Date,
    String,
    case,
    cast,
    distinct,
    func,
    insert,
    or_,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .analysis import ANALYSIS_REVISION, Analysis, analyze
from .features import (
    _bounds,
    build_timeline,
    position_kind,
    priority_reasons,
    reporting_days,
    select_priority,
    visible_group,
)
from .features import heatmap as build_heatmap
from .inputs import Dataset, InputError, parse_sources
from .observation import ObservationPeriod, validate_observations
from .participant_data import observation_period_for_sources, participant_period_for_sources
from .quality_detail import read_quality_detail
from .replay import replay_slice
from .rules import (
    DEFAULT_MIN_STORES,
    DEFAULT_WINDOW_MINUTES,
    INCIDENT_RULE,
    QUALITY_RULE,
    SHIFT_RULE,
    WINDOW_BOUNDARY,
    compose_incident_timeline,
    group_incidents,
    incident_token,
    merge_pair_snapshot,
    pair_snapshots,
    parse_incident_token,
    quality_snapshot,
    shift_plan,
)
from .schemas import (
    AuditEvent,
    CheckDetail,
    CheckResult,
    CompareItem,
    CompareResult,
    Heatmap,
    Measures,
    PriorityCheck,
    StoreMeasures,
    Summary,
    TimelineEvent,
)
from .storage import (
    Batch,
    Check,
    CheckEvent,
    ImportIssue,
    PairBlock,
    PairState,
    QualityDay,
    SourceRow,
)

SOURCES = {
    "labels": "changed_at",
    "cash_prices": "active_from",
    "complaints": "complaint_time",
}
RISK_ORDER = {"high": 0, "medium": 1, "low": 2}
TRANSITIONS = {"open": {"confirmed", "dismissed"}, "confirmed": {"resolved"}}
FingerprintSources = Mapping[str, tuple[str, bytes]]


class InvalidTransition(ValueError):
    pass


class ObservationInputError(InputError):
    """A valid source format with an invalid observation window."""


class DerivedMissing(RuntimeError):
    """A large batch has no prepared aggregate for this screen."""


def encode(value):
    return jsonable_encoder(value, custom_encoder={Decimal: lambda amount: format(amount, "f")})


def fingerprint(
    sources: FingerprintSources,
    timezone: str,
    cutoff: datetime | None,
    print_delay_minutes: int,
    period: ObservationPeriod | None = None,
) -> str:
    digest = sha256()
    args = [
        str(ANALYSIS_REVISION),
        timezone,
        str(print_delay_minutes),
        cutoff.astimezone(UTC).isoformat() if cutoff else "",
        period.start.isoformat() if period else "",
        period.end.isoformat() if period else "",
    ]
    for value in args:
        digest.update(value.encode())
        digest.update(b"\0")
    for kind in SOURCES:
        filename, data = sources[kind]
        digest.update(filename.rsplit(".", 1)[-1].lower().encode())
        digest.update(b"\0")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def calculate(
    sources: FingerprintSources,
    timezone: str,
    as_of: datetime | None,
    print_delay_minutes: int,
    period: ObservationPeriod | None = None,
) -> tuple[Dataset, Analysis]:
    period, cutoff = resolve_upload_window(sources, timezone, as_of, period)
    dataset = prepare_dataset(sources, timezone, cutoff, period)
    return dataset, analyze(dataset, as_of=cutoff, print_delay_minutes=print_delay_minutes)


def resolve_upload_window(
    sources: FingerprintSources,
    timezone: str,
    as_of: datetime | None,
    requested: ObservationPeriod | None,
) -> tuple[ObservationPeriod | None, datetime | None]:
    period = observation_period_for_sources(sources, requested)
    validate_observations(Dataset(), timezone, as_of=as_of, period=period)
    if as_of is None and period is not None:
        as_of = period.cutoff(ZoneInfo(timezone))
    return period, as_of


def prepare_dataset(
    sources: FingerprintSources,
    timezone: str,
    as_of: datetime | None,
    period: ObservationPeriod | None,
) -> Dataset:
    dataset = parse_sources(
        sources, timezone, period=period, participant=participant_period_for_sources(sources) is not None
    )
    try:
        validate_observations(dataset, timezone, as_of=as_of, period=period)
    except ValueError as error:
        raise ObservationInputError(str(error)) from error
    return dataset


def visible_batch_conditions():
    local_cutoff = cast(func.timezone(Batch.timezone, Batch.as_of), Date)
    local_today = cast(func.timezone(Batch.timezone, func.current_timestamp()), Date)
    return Batch.published.is_(True), local_cutoff <= local_today


def batch_statistics(dataset: Dataset, result: Analysis) -> dict:
    stores: dict[str, dict[str, int]] = {}

    def for_store(store_id: str) -> dict[str, int]:
        return stores.setdefault(
            store_id, {"complaints": 0, "promo_positions": 0, "promo_mismatches": 0}
        )

    for kind, field in SOURCES.items():
        for row in getattr(dataset, kind):
            if getattr(row, field) <= result.as_of:
                store = for_store(row.store_id)
                if kind == "complaints":
                    store["complaints"] += 1

    for store_id, _ in result.promo_positions:
        for_store(store_id)["promo_positions"] += 1
    for store_id, _ in result.promo_mismatches:
        for_store(store_id)["promo_mismatches"] += 1
    return stores


async def existing_batch(session: AsyncSession, key: str) -> Batch | None:
    return await session.scalar(select(Batch).where(Batch.fingerprint == key))


async def add_batch(
    session: AsyncSession,
    *,
    key: str,
    dataset: Dataset,
    result: Analysis,
    timezone: str,
    print_delay_minutes: int,
    uploaded_at: datetime | None = None,
) -> Batch:
    """Insert one batch and its details. The caller owns the transaction."""
    now = uploaded_at or datetime.now(UTC)
    batch = Batch(
        fingerprint=key,
        uploaded_at=now,
        as_of=result.as_of,
        timezone=timezone,
        print_delay_minutes=print_delay_minutes,
        counts={
            **{kind: len(getattr(dataset, kind)) for kind in SOURCES},
            "import_issues": len(dataset.issues),
            "blocked_positions": len(dataset.blocked_positions),
            "checks": len(result.findings),
        },
        metrics=batch_statistics(dataset, result),
    )
    session.add(batch)
    await session.flush()
    await write_part(session, batch, dataset, result, now)
    return batch


async def _copy_source_rows(session, batch: Batch, dataset: Dataset) -> None:
    """Load normalized rows with COPY. It was faster than chunked inserts on this host."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for kind, time_field in SOURCES.items():
        for row in getattr(dataset, kind):
            writer.writerow(
                [
                    str(batch.id),
                    dataset.part_id,
                    kind,
                    row.row_number,
                    row.store_id,
                    row.product_id,
                    getattr(row, time_field).isoformat(),
                    json.dumps(encode(asdict(row) | {"part_id": dataset.part_id}), ensure_ascii=False),
                ]
            )
    if buffer.tell() == 0:
        return
    connection = await session.connection()
    raw = await connection.get_raw_connection()
    await raw.driver_connection.copy_to_table(
        "price_source_rows",
        source=io.BytesIO(buffer.getvalue().encode()),
        columns=[
            "batch_id",
            "part_id",
            "kind",
            "row_number",
            "store_id",
            "product_id",
            "occurred_at",
            "data",
        ],
        format="csv",
        force_not_null=["part_id"],
    )


async def write_part(
    session,
    batch: Batch,
    dataset: Dataset,
    result: Analysis,
    detected_at: datetime,
    *,
    disjoint_pairs: bool = False,
    continuous_calendar: bool = False,
) -> None:
    """Insert one part into an existing batch. The caller owns the transaction."""
    await _copy_source_rows(session, batch, dataset)
    session.add_all(ImportIssue(batch_id=batch.id, **asdict(issue)) for issue in dataset.issues)
    fields = (
        "store_id",
        "product_id",
        "started_at",
        "ended_at",
        "reason_codes",
        "risk",
        "label_price",
        "cash_price",
        "label_type",
        "label_row",
        "cash_row",
        "complaint_ids",
        "recommendation",
    )
    checks = []
    for finding in result.findings:
        values = asdict(finding)
        check_fields = {field: values.pop(field) for field in fields}
        check = Check(
            batch_id=batch.id,
            detected_at=detected_at,
            part_id=dataset.part_id,
            cash_source=values.get("cash_source"),
            cash_active_from=values.get("cash_active_from"),
            evidence=encode(values),
            **check_fields,
        )
        checks.append(check)
        session.add(check)
    await session.flush()
    await _store_derived(
        session,
        batch,
        dataset,
        result,
        checks,
        disjoint_pairs=disjoint_pairs,
        continuous_calendar=continuous_calendar,
    )


def _pair_state_dict(row: PairState) -> dict:
    return {
        "store_id": row.store_id,
        "product_id": row.product_id,
        "label_price": row.label_price,
        "cash_price": row.cash_price,
        "kind": row.kind,
        "status": row.status,
        "check_id": row.check_id,
        "part_id": row.part_id,
    }


async def _pair_states_for(session, batch_id, keys: list[tuple[str, str]]) -> dict:
    """Load pair states for this part only. A full-batch scan does not fit the large profile."""
    found = {}
    for offset in range(0, len(keys), 400):
        piece = keys[offset : offset + 400]
        rows = await session.scalars(
            select(PairState).where(
                PairState.batch_id == batch_id,
                tuple_(PairState.store_id, PairState.product_id).in_(piece),
            )
        )
        for row in rows:
            found[(row.store_id, row.product_id)] = row
    return found


async def _store_derived(
    session,
    batch,
    dataset,
    result,
    checks,
    *,
    disjoint_pairs=False,
    continuous_calendar=False,
) -> None:
    """Quality cells, block reasons and comparison snapshots for this part."""
    cells = quality_snapshot(
        dataset.labels,
        dataset.cash_prices,
        dataset.complaints,
        invalid_pairs=set(dataset.blocked_invalid),
        conflict_pairs=set(dataset.blocked_conflict),
        block_times=dataset.block_times,
        price_blocks=dataset.price_blocks,
        timezone=batch.timezone,
        as_of=result.as_of,
        part_id=dataset.part_id,
        continuous_calendar=continuous_calendar,
    )
    for cell in cells:
        session.add(
            QualityDay(
                batch_id=batch.id,
                part_id=dataset.part_id,
                store_id=cell["store_id"],
                day=datetime.fromisoformat(cell["day"]).date(),
                observed=cell["observed"],
                comparable=cell["comparable"],
                missing_price=cell["missing_price"],
                conflict=cell["conflict"],
                invalid=cell["invalid"],
                discrepancies=cell["discrepancies"],
                complaints=cell["complaints"],
            )
        )
    blocked = set(dataset.blocked_invalid) | set(dataset.blocked_conflict)
    existing_blocks = set()
    keys = sorted(blocked)
    if not disjoint_pairs:
        for offset in range(0, len(keys), 400):
            existing_blocks.update(
                await session.execute(
                    select(PairBlock.store_id, PairBlock.product_id).where(
                        PairBlock.batch_id == batch.id,
                        tuple_(PairBlock.store_id, PairBlock.product_id).in_(keys[offset : offset + 400]),
                    )
                )
            )
    for store_id, product_id in blocked:
        if (store_id, product_id) in existing_blocks:
            continue
        reasons = []
        if (store_id, product_id) in dataset.blocked_invalid:
            reasons.append("invalid")
        if (store_id, product_id) in dataset.blocked_conflict:
            reasons.append("conflict")
        session.add(
            PairBlock(
                batch_id=batch.id,
                part_id=dataset.part_id,
                store_id=store_id,
                product_id=product_id,
                reasons=",".join(reasons),
                events=[
                    encode(asdict(event) | {"part_id": dataset.part_id})
                    for event in dataset.price_blocks[(store_id, product_id)]
                ]
                if (store_id, product_id) in dataset.price_blocks
                else None,
            )
        )
    collapsed: dict[tuple[str, str], dict] = {}
    for row in pair_snapshots(dataset, result, checks):
        incoming = {**row, "part_id": dataset.part_id}
        key = (incoming["store_id"], incoming["product_id"])
        previous = collapsed.get(key)
        collapsed[key] = incoming if previous is None else merge_pair_snapshot(previous, incoming)
    if disjoint_pairs and collapsed:
        # Manifest range validation assigns a complete product history to one part.
        await session.execute(
            insert(PairState),
            [{"batch_id": batch.id, **snapshot} for snapshot in collapsed.values()],
        )
    elif collapsed:
        existing = await _pair_states_for(session, batch.id, list(collapsed))
        for key, incoming in collapsed.items():
            current = existing.get(key)
            merged = merge_pair_snapshot(None if current is None else _pair_state_dict(current), incoming)
            if current is None:
                session.add(PairState(batch_id=batch.id, **merged))
            else:
                current.part_id = merged["part_id"]
                current.label_price = merged["label_price"]
                current.cash_price = merged["cash_price"]
                current.kind = merged["kind"]
                current.status = merged["status"]
                current.check_id = merged["check_id"]
    await session.flush()


async def save_batch(
    session: AsyncSession,
    *,
    key: str,
    dataset: Dataset,
    result: Analysis,
    timezone: str,
    print_delay_minutes: int,
) -> tuple[Batch, bool]:
    try:
        batch = await add_batch(
            session,
            key=key,
            dataset=dataset,
            result=result,
            timezone=timezone,
            print_delay_minutes=print_delay_minutes,
        )
        await session.commit()
        return batch, True
    except IntegrityError:
        await session.rollback()
        replay = await existing_batch(session, key)
        if replay:
            return replay, False
        raise


def ordered_checks():
    return (
        case(RISK_ORDER, value=Check.risk, else_=3),
        Check.ended_at.is_not(None),
        Check.store_id,
        Check.product_id,
        Check.started_at,
        Check.id,
    )


async def check_detail(session: AsyncSession, check: Check) -> CheckDetail:
    batch = await session.get(Batch, check.batch_id)
    inputs: dict[str, list[dict]] = {kind: [] for kind in SOURCES}
    all_rows = {kind: [] for kind in SOURCES}
    rows = await session.scalars(
        select(SourceRow)
        .where(
            SourceRow.batch_id == check.batch_id,
            SourceRow.store_id == check.store_id,
            SourceRow.product_id == check.product_id,
        )
        .order_by(SourceRow.occurred_at, SourceRow.row_number)
    )
    complaint_ids = set(check.complaint_ids)
    for row in rows:
        all_rows[row.kind].append(dict(row.data))
        same_part = not check.part_id or row.part_id == check.part_id
        if (
            (row.kind == "labels" and row.row_number == check.label_row and same_part)
            or (row.kind == "cash_prices" and row.row_number == check.cash_row and same_part)
            or (row.kind == "complaints" and row.data["case_id"] in complaint_ids)
        ):
            data = dict(row.data)
            if (
                row.kind == "labels"
                and check.evidence.get("printed_at") is None
                and "print_time_invalid" not in check.reason_codes
            ):
                data["printed_at"] = None
            inputs[row.kind].append(data)
    history = await session.scalars(
        select(CheckEvent).where(CheckEvent.check_id == check.id).order_by(CheckEvent.id)
    )
    timeline = []
    if batch is not None:
        timeline = [
            TimelineEvent.model_validate(event)
            for event in build_timeline(
                all_rows["labels"],
                all_rows["cash_prices"],
                all_rows["complaints"],
                as_of=batch.as_of,
                print_delay=timedelta(minutes=batch.print_delay_minutes),
            )
        ]
    return CheckDetail(
        **CheckResult.model_validate(check).model_dump(exclude={"cash_minus_label"}),
        inputs=inputs,
        history=[AuditEvent.model_validate(event) for event in history],
        timeline=timeline,
    )


def _stored_blocks(block: PairBlock | None) -> list[dict]:
    if block is None:
        return []
    if block.events:
        return [dict(event) for event in block.events]
    reasons = [part for part in (block.reasons or "").split(",") if part] or ["conflict"]
    return [
        {
            "reason": reason,
            "occurred_at": None,
            "source": "",
            "row_number": 0,
            "part_id": block.part_id,
        }
        for reason in reasons
    ]


async def check_replay(session: AsyncSession, check: Check, batch: Batch, as_of: datetime) -> dict:
    """Read the pair's saved rows and describe them at `as_of`. Nothing is written."""
    rows = list(
        await session.scalars(
            select(SourceRow)
            .where(
                SourceRow.batch_id == check.batch_id,
                SourceRow.store_id == check.store_id,
                SourceRow.product_id == check.product_id,
            )
            .order_by(SourceRow.occurred_at, SourceRow.row_number, SourceRow.id)
        )
    )
    block = await session.scalar(
        select(PairBlock).where(
            PairBlock.batch_id == check.batch_id,
            PairBlock.store_id == check.store_id,
            PairBlock.product_id == check.product_id,
        )
    )
    grouped: dict[str, list[dict]] = {kind: [] for kind in SOURCES}
    for row in rows:
        payload = dict(row.data)
        payload["store_id"] = row.store_id
        payload["product_id"] = row.product_id
        payload["row_number"] = row.row_number
        payload["part_id"] = row.part_id
        grouped[row.kind].append(payload)
    viewed = replay_slice(
        labels=grouped["labels"],
        cash_rows=grouped["cash_prices"],
        complaints=grouped["complaints"],
        block_events=_stored_blocks(block),
        as_of=as_of,
        batch_as_of=batch.as_of,
        print_delay_minutes=batch.print_delay_minutes,
        store_id=check.store_id,
        product_id=check.product_id,
    )
    viewed["check_id"] = check.id
    viewed["batch_id"] = batch.id
    viewed["store_id"] = check.store_id
    viewed["product_id"] = check.product_id
    viewed["timezone"] = batch.timezone
    return viewed


async def record_status(
    session: AsyncSession,
    check: Check,
    status: str,
    note: str | None,
) -> None:
    previous = check.status
    if status == previous:
        return
    if status not in TRANSITIONS.get(previous, set()):
        raise InvalidTransition(f"Переход {previous} → {status} недопустим")
    now = datetime.now(UTC)
    check.status = status
    if status == "resolved":
        check.resolved_at = now
    else:
        check.checked_at = now
    session.add(
        CheckEvent(
            check_id=check.id,
            previous_status=previous,
            new_status=status,
            occurred_at=now,
            note=note.strip() or None if note else None,
        )
    )
    await session.execute(update(PairState).where(PairState.check_id == check.id).values(status=status))
    await session.flush()


def _price_rows(checks: list[Check]) -> list[Check]:
    return [row for row in checks if "price_difference" in (row.reason_codes or [])]


def measure(checks: list[Check], data: dict[str, int]) -> Measures:
    counts = Counter(row.status for row in checks)
    confirmed = counts["confirmed"] + counts["resolved"]
    evaluated = confirmed + counts["dismissed"]
    minutes = [
        (row.resolved_at - row.detected_at).total_seconds() / 60
        for row in checks
        if row.status == "resolved" and row.resolved_at is not None
    ]
    priced = _price_rows(checks)
    price_counts = Counter(row.status for row in priced)
    price_confirmed = price_counts["confirmed"] + price_counts["resolved"]
    price_evaluated = price_confirmed + price_counts["dismissed"]
    price_minutes = [
        (row.resolved_at - row.detected_at).total_seconds() / 60
        for row in priced
        if row.status == "resolved" and row.resolved_at is not None
    ]
    promo = data.get("promo_positions", 0)
    mismatches = data.get("promo_mismatches", 0)
    return Measures(
        potential_discrepancies=len(priced),
        checks=len(checks),
        checked_with_outcome=evaluated,
        confirmed_checks=confirmed,
        confirmed_share=round(confirmed / evaluated, 6) if evaluated else None,
        resolved_checks=len(minutes),
        average_resolution_minutes=round(sum(minutes) / len(minutes), 4) if minutes else None,
        price_complaints=data.get("complaints", 0),
        comparable_promo_positions=promo,
        promo_positions_with_discrepancies=mismatches,
        promo_discrepancy_share=round(mismatches / promo, 6) if promo else None,
        price_difference_episodes=len(priced),
        price_difference_pairs=len({(row.store_id, row.product_id) for row in priced}),
        price_confirmed_numerator=price_confirmed,
        price_confirmed_denominator=price_evaluated,
        price_confirmed_share=round(price_confirmed / price_evaluated, 6) if price_evaluated else None,
        price_resolved_checks=len(price_minutes),
        price_average_resolution_minutes=(
            round(sum(price_minutes) / len(price_minutes), 4) if price_minutes else None
        ),
    )


def summarize(batch: Batch, checks: list[Check]) -> Summary:
    by_store = defaultdict(list)
    for check in checks:
        by_store[check.store_id].append(check)
    stores = []
    totals: Counter[str] = Counter()
    for store_id in sorted(set(batch.metrics) | set(by_store)):
        data = batch.metrics.get(store_id, {})
        totals.update(data)
        rows = by_store[store_id]
        active = Counter(row.risk for row in rows if row.status in ("open", "confirmed"))
        stores.append(
            StoreMeasures(
                store_id=store_id,
                risk=next((risk for risk in RISK_ORDER if active[risk]), "none"),
                open_checks_by_risk={risk: active[risk] for risk in RISK_ORDER},
                **measure(rows, data).model_dump(),
            )
        )
    return Summary(
        batch_id=batch.id, as_of=batch.as_of, stores=stores, **measure(checks, totals).model_dump()
    )


def as_priority(check: Check) -> PriorityCheck:
    payload = CheckResult.model_validate(check).model_dump()
    payload["priority_reasons"] = priority_reasons(check)
    return PriorityCheck.model_validate(payload)


async def priority_queue(session: AsyncSession, batch: Batch, store_id: str) -> list[PriorityCheck]:
    checks = list(
        await session.scalars(
            select(Check).where(Check.batch_id == batch.id, Check.store_id == store_id)
        )
    )
    return [as_priority(check) for check in select_priority(checks, store_id)]


async def risk_heatmap(session: AsyncSession, batch: Batch) -> Heatmap:
    if _volume(batch) > 20_000:
        return Heatmap.model_validate(await _heatmap_aggregated(session, batch))
    checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
    rows = await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id))
    moments: dict[str, list] = {}
    for row in rows:
        moments.setdefault(row.store_id, []).append(row.occurred_at)
    return Heatmap.model_validate(
        build_heatmap(checks, moments, timezone=batch.timezone, as_of=batch.as_of)
    )


async def _heatmap_aggregated(session: AsyncSession, batch: Batch) -> dict:
    """Store-day discrepancy counts without loading the batch into Python."""
    zone = ZoneInfo(batch.timezone)
    as_of = batch.as_of.astimezone(UTC)
    first_at = await session.scalar(
        select(func.min(SourceRow.occurred_at)).where(
            SourceRow.batch_id == batch.id,
            SourceRow.occurred_at <= as_of,
        )
    )
    if first_at is None:
        return {"days": [], "rows": []}
    first = first_at.astimezone(zone).date()
    last = as_of.astimezone(zone).date()
    counts: dict[tuple[str, date], int] = {}
    if (last - first).days + 1 <= 366:
        days = reporting_days(
            [first_at], timezone=batch.timezone, as_of=as_of, first_observed=first
        )
    else:
        observed = await session.execute(
            text(
                """
                SELECT day FROM (
                    SELECT (occurred_at AT TIME ZONE :tz)::date AS day
                    FROM price_source_rows
                    WHERE batch_id = :batch AND occurred_at <= :as_of
                    UNION
                    SELECT (started_at AT TIME ZONE :tz)::date AS day
                    FROM price_checks
                    WHERE batch_id = :batch AND started_at <= :as_of
                      AND position('price_difference' in reason_codes::text) > 0
                    UNION
                    SELECT (ended_at AT TIME ZONE :tz)::date AS day
                    FROM price_checks
                    WHERE batch_id = :batch AND started_at <= :as_of AND ended_at <= :as_of
                      AND position('price_difference' in reason_codes::text) > 0
                ) observed_days
                WHERE day >= :first_day AND day <= :last_day
                ORDER BY day
                """
            ),
            {
                "batch": batch.id,
                "as_of": as_of,
                "tz": batch.timezone,
                "first_day": first,
                "last_day": last,
            },
        )
        days = reporting_days(
            [row.day for row in observed],
            timezone=batch.timezone,
            as_of=as_of,
            first_observed=first,
        )

    # Keep below PostgreSQL's 65,535 bind-parameter ceiling, even if a sparse
    # source still contains observations on tens of thousands of distinct days.
    for offset in range(0, len(days), 10_000):
        page = days[offset : offset + 10_000]
        page_params: dict = {"batch": batch.id, "as_of": as_of}
        value_rows = []
        for index, day in enumerate(page):
            start, end = _bounds(day, zone)
            page_params[f"d{index}"] = day
            page_params[f"s{index}"] = start
            page_params[f"e{index}"] = end
            value_rows.append(
                f"(CAST(:d{index} AS date), CAST(:s{index} AS timestamptz), CAST(:e{index} AS timestamptz))"
            )
        counted = await session.execute(
            text(
                f"""
                SELECT bounds.day, c.store_id, count(DISTINCT c.product_id)
                FROM (VALUES {", ".join(value_rows)}) AS bounds(day, day_start, day_end)
                JOIN price_checks c
                  ON c.batch_id = :batch
                 AND c.started_at <= :as_of
                 AND c.started_at < bounds.day_end
                 AND (c.ended_at IS NULL OR c.ended_at > bounds.day_start)
                 AND position('price_difference' in c.reason_codes::text) > 0
                GROUP BY bounds.day, c.store_id
                """
            ),
            page_params,
        )
        for day, store_id, products in counted:
            counts[(store_id, day)] = int(products)
    observed = await session.execute(
        text(
            """
            SELECT store_id, (occurred_at AT TIME ZONE :tz)::date AS day
            FROM price_source_rows
            WHERE batch_id = :batch AND occurred_at <= :as_of
            GROUP BY store_id, day
            """
        ),
        {"batch": batch.id, "as_of": as_of, "tz": batch.timezone},
    )
    source_days: dict[str, set[date]] = {}
    for store_id, day in observed:
        source_days.setdefault(store_id, set()).add(day)
    stores = await session.execute(
        text(
            """
            SELECT store_id FROM price_source_rows WHERE batch_id = :batch
            UNION
            SELECT store_id FROM price_checks WHERE batch_id = :batch
            """
        ),
        {"batch": batch.id},
    )
    rows = []
    for store_id in sorted(store for (store,) in stores):
        cells = []
        seen = source_days.get(store_id, set())
        for day in days:
            products = counts.get((store_id, day))
            if products is None and day not in seen:
                cells.append({"day": day.isoformat(), "count": None})
            else:
                cells.append({"day": day.isoformat(), "count": products or 0})
        rows.append({"store_id": store_id, "cells": cells})
    return {"days": [day.isoformat() for day in days], "rows": rows}


def _latest(rows: list[dict], moment_field: str, price_field: str, as_of: datetime):
    chosen = None
    chosen_at = None
    for row in rows:
        moment = row.get(moment_field)
        if moment is None or moment > as_of:
            continue
        if chosen_at is None or moment >= chosen_at:
            chosen, chosen_at = row, moment
    if chosen is None:
        return None
    from .features import decimal

    return decimal(chosen.get(price_field))


async def _batch_states(session: AsyncSession, batch: Batch):
    checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
    current: dict[tuple[str, str], Check] = {}
    for check in checks:
        if check.ended_at is not None:
            continue
        key = (check.store_id, check.product_id)
        previous = current.get(key)
        if previous is None or check.started_at >= previous.started_at:
            current[key] = check
    sources = await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id))
    grouped: dict[tuple[str, str], dict[str, list]] = {}
    for row in sources:
        slot = grouped.setdefault((row.store_id, row.product_id), {"labels": [], "cash_prices": []})
        if row.kind in slot:
            slot[row.kind].append(row.data | {"_at": row.occurred_at})
    states = {}
    for key in set(current) | set(grouped):
        check = current.get(key)
        bucket = grouped.get(key, {"labels": [], "cash_prices": []})
        label = _latest(bucket["labels"], "_at", "price_label", batch.as_of)
        cash = _latest(bucket["cash_prices"], "_at", "cash_price", batch.as_of)
        if check is not None:
            label = check.label_price if check.label_price is not None else label
            cash = check.cash_price if check.cash_price is not None else cash
            kind = position_kind(label, cash, check.reason_codes)
        else:
            kind = position_kind(label, cash, ())
        states[key] = {
            "kind": kind,
            "label": label,
            "cash": cash,
            "check_id": check.id if check else None,
            "status": check.status if check else None,
        }
    return states


async def _stored_states(session: AsyncSession, batch: Batch) -> dict | None:
    found = await session.scalar(
        select(PairState.id).where(PairState.batch_id == batch.id).limit(1)
    )
    if found is None:
        return None
    rows = await session.scalars(select(PairState).where(PairState.batch_id == batch.id))
    states = {}
    for row in rows:
        states[(row.store_id, row.product_id)] = {
            "kind": row.kind,
            "label": row.label_price,
            "cash": row.cash_price,
            "check_id": row.check_id,
            "status": row.status,
        }
    return states


def _compare_from_states(previous: Batch, current: Batch, old: dict, new: dict, offset: int, limit: int):
    grouped = {"appeared": [], "repeating": [], "aligned": [], "insufficient": []}
    for key in sorted(set(old) | set(new)):
        before = old.get(key)
        after = new.get(key)
        group = visible_group(
            None if before is None else before["kind"],
            "insufficient" if after is None else after["kind"],
        )
        if group is None:
            continue
        grouped[group].append(
            CompareItem(
                store_id=key[0],
                product_id=key[1],
                previous_label=None if before is None else before["label"],
                previous_cash=None if before is None else before["cash"],
                current_label=None if after is None else after["label"],
                current_cash=None if after is None else after["cash"],
                previous_check_id=None if before is None else before["check_id"],
                previous_status=None if before is None else before["status"],
            )
        )
    totals = {name: len(items) for name, items in grouped.items()}
    page = {name: items[offset : offset + limit] for name, items in grouped.items()}
    return CompareResult(
        previous_batch_id=previous.id,
        current_batch_id=current.id,
        offset=offset,
        limit=limit,
        appeared_total=totals["appeared"],
        repeating_total=totals["repeating"],
        aligned_total=totals["aligned"],
        insufficient_total=totals["insufficient"],
        **page,
    )


async def compare_batches(
    session: AsyncSession,
    previous: Batch,
    current: Batch,
    *,
    offset: int = 0,
    limit: int = 100,
) -> CompareResult:
    old = await _stored_states(session, previous)
    new = await _stored_states(session, current)
    if old is None or new is None:
        volume = sum(previous.counts.get(kind, 0) for kind in SOURCES) + sum(
            current.counts.get(kind, 0) for kind in SOURCES
        )
        if volume > 20_000:
            raise DerivedMissing("Для этих загрузок нет подготовленного сравнения")
        old = old if old is not None else await _batch_states(session, previous)
        new = new if new is not None else await _batch_states(session, current)
    return _compare_from_states(previous, current, old, new, offset, limit)


def _share(numerator: int, denominator: int):
    if not denominator:
        return None
    return round(numerator / denominator, 6)


def _average(total, count: int):
    if not count:
        return None
    return round(float(total) / count, 4)


def summary_from_counts(batch: Batch, rows: list[dict], pairs: dict[str, int], minutes: dict) -> Summary:
    """Build the overview from grouped counters. Employee status changes are included."""
    by_store: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_store[row["store_id"]].append(row)
    stores = []
    total_rows: list[dict] = []
    total_pairs = 0
    total_minutes = {"resolved": 0, "resolved_sum": 0, "priced_resolved": 0, "priced_sum": 0}
    metric_totals: Counter[str] = Counter()
    for store_id in sorted(set(batch.metrics) | set(by_store) | set(pairs) | set(minutes)):
        data = batch.metrics.get(store_id, {})
        metric_totals.update(data)
        store_rows = by_store.get(store_id, [])
        total_rows.extend(store_rows)
        total_pairs += pairs.get(store_id, 0)
        timing = minutes.get(store_id, {})
        for key in total_minutes:
            total_minutes[key] += timing.get(key, 0)
        stores.append(_store_measures(store_id, store_rows, data, pairs.get(store_id, 0), timing))
    return Summary(
        batch_id=batch.id,
        as_of=batch.as_of,
        stores=stores,
        **_measures(total_rows, metric_totals, total_pairs, total_minutes).model_dump(),
    )


def _store_measures(store_id, rows, data, pair_count, timing) -> StoreMeasures:
    active = Counter()
    for row in rows:
        if row["status"] in ("open", "confirmed"):
            active[row["risk"]] += row["checks"]
    return StoreMeasures(
        store_id=store_id,
        risk=next((risk for risk in RISK_ORDER if active[risk]), "none"),
        open_checks_by_risk={risk: active[risk] for risk in RISK_ORDER},
        **_measures(rows, data, pair_count, timing).model_dump(),
    )


def _measures(rows, data, pair_count, timing) -> Measures:
    counts = Counter()
    priced_counts = Counter()
    for row in rows:
        counts[row["status"]] += row["checks"]
        priced_counts[row["status"]] += row["priced"]
    confirmed = counts["confirmed"] + counts["resolved"]
    evaluated = confirmed + counts["dismissed"]
    price_confirmed = priced_counts["confirmed"] + priced_counts["resolved"]
    price_evaluated = price_confirmed + priced_counts["dismissed"]
    resolved = int(timing.get("resolved", 0))
    priced_resolved = int(timing.get("priced_resolved", 0))
    promo = data.get("promo_positions", 0)
    mismatches = data.get("promo_mismatches", 0)
    priced_episodes = sum(priced_counts.values())
    return Measures(
        potential_discrepancies=priced_episodes,
        checks=sum(counts.values()),
        checked_with_outcome=evaluated,
        confirmed_checks=confirmed,
        confirmed_share=_share(confirmed, evaluated),
        resolved_checks=resolved,
        average_resolution_minutes=_average(timing.get("resolved_sum", 0), resolved),
        price_complaints=data.get("complaints", 0),
        comparable_promo_positions=promo,
        promo_positions_with_discrepancies=mismatches,
        promo_discrepancy_share=_share(mismatches, promo),
        price_difference_episodes=priced_episodes,
        price_difference_pairs=pair_count,
        price_confirmed_numerator=price_confirmed,
        price_confirmed_denominator=price_evaluated,
        price_confirmed_share=_share(price_confirmed, price_evaluated),
        price_resolved_checks=priced_resolved,
        price_average_resolution_minutes=_average(timing.get("priced_sum", 0), priced_resolved),
    )


async def summary(session: AsyncSession, batch: Batch) -> Summary:
    grouped = await session.execute(
        select(
            Check.store_id,
            Check.status,
            Check.risk,
            func.count(),
            func.count().filter(cast_reason()),
        )
        .where(Check.batch_id == batch.id)
        .group_by(Check.store_id, Check.status, Check.risk)
    )
    rows = [
        {
            "store_id": store_id,
            "status": status,
            "risk": risk,
            "checks": int(checks),
            "priced": int(priced_count),
        }
        for store_id, status, risk, checks, priced_count in grouped
    ]
    pair_rows = await session.execute(
        select(Check.store_id, func.count(distinct(Check.product_id)))
        .where(Check.batch_id == batch.id, cast_reason())
        .group_by(Check.store_id)
    )
    pairs = {store_id: int(count) for store_id, count in pair_rows}
    minutes_expr = func.extract("epoch", Check.resolved_at - Check.detected_at) / 60.0
    resolved_rows = await session.execute(
        select(
            Check.store_id,
            func.count(),
            func.coalesce(func.sum(minutes_expr), 0),
            func.count().filter(cast_reason()),
            func.coalesce(func.sum(minutes_expr).filter(cast_reason()), 0),
        )
        .where(
            Check.batch_id == batch.id,
            Check.status == "resolved",
            Check.resolved_at.is_not(None),
        )
        .group_by(Check.store_id)
    )
    minutes = {
        store_id: {
            "resolved": int(resolved),
            "resolved_sum": total,
            "priced_resolved": int(priced_resolved),
            "priced_sum": priced_total,
        }
        for store_id, resolved, total, priced_resolved, priced_total in resolved_rows
    }
    return summary_from_counts(batch, rows, pairs, minutes)


def cast_reason():
    return cast(Check.reason_codes, String).contains("price_difference")


def check_day_conditions(start: datetime, end: datetime):
    return Check.started_at < end, or_(Check.ended_at.is_(None), Check.ended_at > start), cast_reason()


def _volume(batch: Batch) -> int:
    return sum(int(batch.counts.get(name, 0) or 0) for name in (*SOURCES, "checks"))


async def shift_queue(session: AsyncSession, batch: Batch, store_id: str, limit: int, offset: int):
    checks = list(
        await session.scalars(
            select(Check).where(
                Check.batch_id == batch.id,
                Check.store_id == store_id,
                Check.status.in_(("open", "confirmed")),
                Check.ended_at.is_(None),
            )
        )
    )
    chosen, available, reasons = shift_plan(checks, store_id, offset + limit)
    page = chosen[offset:]
    page_reasons = reasons[offset:]
    note = None
    if available < limit and offset == 0:
        note = (
            f"Подходящих позиций {available}. Это меньше запрошенных {limit}."
            if available
            else "Нет актуальных проверок со статусами «открыта» и «подтверждена»."
        )
    items = []
    for check, reason in zip(page, page_reasons, strict=True):
        payload = CheckResult.model_validate(check).model_dump()
        payload["priority_reasons"] = reason
        items.append(PriorityCheck.model_validate(payload))
    return {
        "store_id": store_id,
        "requested": limit,
        "available": available,
        "total": available,
        "offset": offset,
        "limit": limit,
        "note": note,
        "rule": SHIFT_RULE,
        "items": items,
    }


async def incident_page(
    session: AsyncSession,
    batch: Batch,
    *,
    store_id: str | None,
    period_start: datetime | None,
    period_end: datetime | None,
    offset: int,
    limit: int,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
    min_stores: int = DEFAULT_MIN_STORES,
):
    if _volume(batch) > 20_000 and batch.counts.get("import_mode") == "manifest":
        return await _incident_sql(
            session,
            batch,
            store_id=store_id,
            period_start=period_start,
            period_end=period_end,
            offset=offset,
            limit=limit,
            window_minutes=window_minutes,
            min_stores=min_stores,
        )
    checks = list(
        await session.scalars(
            select(Check).where(Check.batch_id == batch.id, cast_reason())
        )
    )
    grouped = group_incidents(
        checks,
        window_minutes=window_minutes,
        min_stores=min_stores,
        store_id=store_id,
        period_start=period_start,
        period_end=period_end,
    )
    groups = grouped["groups"]
    return {
        **grouped,
        "groups": groups[offset : offset + limit],
        "total": len(groups),
        "offset": offset,
        "limit": limit,
    }


def _eligible_filters(batch, period_start, period_end, window_minutes):
    filters = [
        Check.batch_id == batch.id,
        cast_reason(),
        ~cast(Check.reason_codes, String).contains("source_conflict"),
        Check.label_price.is_not(None),
        Check.cash_price.is_not(None),
        Check.label_price != Check.cash_price,
        Check.cash_source.is_not(None),
        Check.cash_source != "",
        Check.cash_active_from.is_not(None),
    ]
    if period_start is not None:
        filters.append(Check.cash_active_from >= period_start)
    if period_end is not None:
        filters.append(Check.cash_active_from < period_end)
    seconds = window_minutes * 60
    bucket = func.to_timestamp(
        func.floor(func.extract("epoch", Check.cash_active_from) / seconds) * seconds
    )
    direction = case(
        (Check.cash_price > Check.label_price, "cash_higher"),
        else_="cash_lower",
    )
    return filters, bucket, direction


async def _incident_sql(
    session, batch, *, store_id, period_start, period_end, offset, limit, window_minutes, min_stores
):
    filters, bucket, direction = _eligible_filters(batch, period_start, period_end, window_minutes)
    eligible = int(
        await session.scalar(select(func.count()).select_from(Check).where(*filters)) or 0
    )
    pair_key = func.concat(Check.store_id, "\x1f", Check.product_id)
    having = [func.count(distinct(Check.store_id)) >= min_stores]
    if store_id:
        having.append(func.bool_or(Check.store_id == store_id))
    statement = (
        select(
            Check.cash_source,
            direction,
            bucket,
            func.count(distinct(Check.store_id)),
            func.count(distinct(pair_key)),
            func.count(),
        )
        .where(*filters)
        .group_by(Check.cash_source, direction, bucket)
        .having(*having)
    )
    rows = list(await session.execute(statement.order_by(Check.cash_source, direction, bucket)))
    groups = []
    for price_list, way, start, stores, positions, episodes in rows:
        window_start = start if start.tzinfo is not None else start.replace(tzinfo=UTC)
        window_start = window_start.astimezone(UTC)
        groups.append(
            {
                "id": incident_token(price_list, way, window_start),
                "price_list": price_list,
                "direction": way,
                "window_start": window_start,
                "window_end": window_start + timedelta(minutes=window_minutes),
                "stores": int(stores),
                "positions": int(positions),
                "episodes": int(episodes),
                "title": "Возможный массовый инцидент",
                "recommendation": (
                    "Сверить кассовую цену и ценники в магазинах группы. "
                    "Общий прайс-лист — гипотеза о связи, её подтверждает проверка."
                ),
            }
        )
    if eligible == 0:
        availability = "insufficient"
    elif not groups:
        availability = "empty"
    else:
        availability = "ok"
    return {
        "availability": availability,
        "window_minutes": window_minutes,
        "min_stores": min_stores,
        "boundary": WINDOW_BOUNDARY,
        "rule": INCIDENT_RULE,
        "eligible_episodes": eligible,
        "groups": groups[offset : offset + limit],
        "total": len(groups),
        "offset": offset,
        "limit": limit,
    }


async def incident_detail(
    session: AsyncSession,
    batch: Batch,
    token: str,
    *,
    period_start: datetime | None,
    period_end: datetime | None,
    offset: int,
    limit: int,
):
    try:
        price_list, direction, start = parse_incident_token(token)
    except ValueError as exc:
        raise DerivedMissing(str(exc)) from exc
    end = start + timedelta(minutes=DEFAULT_WINDOW_MINUTES)
    filters = [
        Check.batch_id == batch.id,
        cast_reason(),
        ~cast(Check.reason_codes, String).contains("source_conflict"),
        Check.cash_source == price_list,
        Check.cash_active_from >= start,
        Check.cash_active_from < end,
        Check.label_price.is_not(None),
        Check.cash_price.is_not(None),
    ]
    if direction == "cash_higher":
        filters.append(Check.cash_price > Check.label_price)
    else:
        filters.append(Check.cash_price < Check.label_price)
    if period_start is not None:
        filters.append(Check.cash_active_from >= period_start)
    if period_end is not None:
        filters.append(Check.cash_active_from < period_end)
    total = int(await session.scalar(select(func.count()).select_from(Check).where(*filters)) or 0)
    if total == 0:
        raise DerivedMissing("Группа не найдена в выбранном периоде")
    stores = int(
        await session.scalar(select(func.count(distinct(Check.store_id))).where(*filters)) or 0
    )
    positions = int(
        await session.scalar(
            select(func.count(distinct(func.concat(Check.store_id, "\x1f", Check.product_id)))).where(
                *filters
            )
        )
        or 0
    )
    rows = list(
        await session.scalars(
            select(Check)
            .where(*filters)
            .order_by(Check.store_id, Check.product_id, Check.started_at, Check.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return {
        "id": token,
        "title": "Возможный массовый инцидент",
        "price_list": price_list,
        "direction": direction,
        "window_start": start,
        "window_end": end,
        "stores": stores,
        "positions": positions,
        "rule": INCIDENT_RULE,
        "recommendation": (
            "Сверить кассовую цену и ценники в магазинах группы. "
            "Общий прайс-лист — гипотеза о связи, её подтверждает проверка."
        ),
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [CheckResult.model_validate(row) for row in rows],
    }


async def incident_timeline(
    session: AsyncSession,
    batch: Batch,
    token: str,
    *,
    period_start: datetime | None,
    period_end: datetime | None,
    offset: int,
    limit: int,
):
    """Store rows for one incident group. Membership follows the incident list."""
    try:
        price_list, direction, window_start = parse_incident_token(token)
    except ValueError as exc:
        raise DerivedMissing(str(exc)) from exc
    source = func.coalesce(
        func.nullif(Check.cash_source, ""),
        Check.evidence["cash_source"].as_string(),
    )
    filters = [
        Check.batch_id == batch.id,
        cast_reason(),
        ~cast(Check.reason_codes, String).contains("source_conflict"),
        Check.label_price.is_not(None),
        Check.cash_price.is_not(None),
        Check.label_price != Check.cash_price,
        source == price_list,
    ]
    if direction == "cash_higher":
        filters.append(Check.cash_price > Check.label_price)
    elif direction == "cash_lower":
        filters.append(Check.cash_price < Check.label_price)
    checks = list(await session.scalars(select(Check).where(*filters)))
    events = []
    identifiers = [row.id for row in checks]
    for start in range(0, len(identifiers), 400):
        chunk = identifiers[start : start + 400]
        events.extend(
            await session.scalars(select(CheckEvent).where(CheckEvent.check_id.in_(chunk)))
        )
    composed = compose_incident_timeline(
        checks,
        events,
        price_list=price_list,
        direction=direction,
        window_start=window_start,
        period_start=period_start,
        period_end=period_end,
        offset=offset,
        limit=limit,
    )
    if composed is None:
        raise DerivedMissing("Группа не найдена в выбранном периоде")
    composed["id"] = token
    composed["timezone"] = batch.timezone
    return composed


async def quality_map(session: AsyncSession, batch: Batch) -> dict:
    stored = list(
        await session.execute(
            select(
                QualityDay.store_id,
                QualityDay.day,
                func.sum(QualityDay.observed),
                func.sum(QualityDay.comparable),
                func.sum(QualityDay.missing_price),
                func.sum(QualityDay.conflict),
                func.sum(QualityDay.invalid),
                func.sum(QualityDay.discrepancies),
                func.sum(QualityDay.complaints),
            )
            .where(QualityDay.batch_id == batch.id)
            .group_by(QualityDay.store_id, QualityDay.day)
        )
    )
    if not stored:
        if _volume(batch) > 20_000:
            raise DerivedMissing("Показатели качества для этой загрузки ещё не подготовлены")
        return await _quality_live(session, batch)
    cells = {}
    stores = set()
    for store_id, day, observed, comparable, missing, conflict, invalid, discrepancies, complaints in stored:
        observed = int(observed)
        comparable = int(comparable)
        cells[(store_id, day.isoformat())] = {
            "day": day.isoformat(),
            "state": "measured",
            "observed": observed,
            "comparable": comparable,
            "coverage": round(comparable / observed, 6) if observed else None,
            "missing_price": int(missing),
            "conflict": int(conflict),
            "invalid": int(invalid),
            "discrepancies": int(discrepancies),
            "complaints": int(complaints),
        }
        stores.add(store_id)
    return _quality_frame(batch, cells, stores)


async def _quality_live(session, batch) -> dict:
    rows = list(await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id)))
    labels, cash_rows, complaints = [], [], []
    for row in rows:
        payload = dict(row.data)
        payload["part_id"] = row.part_id
        payload["row_number"] = row.row_number
        payload["store_id"] = row.store_id
        payload["product_id"] = row.product_id
        if row.kind == "labels":
            payload["changed_at"] = row.occurred_at
            labels.append(payload)
        elif row.kind == "cash_prices":
            payload["active_from"] = row.occurred_at
            cash_rows.append(payload)
        else:
            payload["complaint_time"] = row.occurred_at
            complaints.append(payload)
    blocks = list(await session.scalars(select(PairBlock).where(PairBlock.batch_id == batch.id)))
    invalid, conflict, times = set(), set(), {}
    for block in blocks:
        pair = (block.store_id, block.product_id)
        if "invalid" in block.reasons.split(","):
            invalid.add(pair)
        if "conflict" in block.reasons.split(","):
            conflict.add(pair)
    snapshot = quality_snapshot(
        labels,
        cash_rows,
        complaints,
        invalid_pairs=invalid,
        conflict_pairs=conflict,
        block_times=times,
        timezone=batch.timezone,
        as_of=batch.as_of,
    )
    cells = {}
    stores = set()
    for cell in snapshot:
        cells[(cell["store_id"], cell["day"])] = {"state": "measured", **cell}
        stores.add(cell["store_id"])
    return _quality_frame(batch, cells, stores)


def _quality_frame(batch, cells: dict, extra_stores: set) -> dict:
    stores = set(batch.metrics) | extra_stores
    if not cells or not stores:
        return {"mode": "quality", "rule": QUALITY_RULE, "days": [], "rows": []}
    measured_days = [date.fromisoformat(day) for _store, day in cells]
    days = [
        day.isoformat()
        for day in reporting_days(
            measured_days,
            timezone=batch.timezone,
            as_of=batch.as_of,
            first_observed=min(measured_days),
        )
    ]
    rows = []
    for store_id in sorted(stores):
        line = []
        for day in days:
            cell = cells.get((store_id, day))
            if cell is None:
                line.append({"day": day, "state": "no_data"})
            else:
                line.append(cell)
        rows.append({"store_id": store_id, "cells": line})
    return {"mode": "quality", "rule": QUALITY_RULE, "days": days, "rows": rows}


async def quality_detail(
    session: AsyncSession,
    batch: Batch,
    *,
    store_id: str,
    day: date,
    reason: str | None,
    offset: int,
    limit: int,
):
    start, end = _bounds(day, ZoneInfo(batch.timezone))
    cutoff = min(batch.as_of, end - timedelta(microseconds=1))
    total, items = (0, [])
    if cutoff >= start:
        total, items = await read_quality_detail(
            session, batch.id, store_id, cutoff, reason or None, offset, limit
        )
    return {
        "store_id": store_id,
        "day": day.isoformat(),
        "rule": QUALITY_RULE,
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": items,
    }


async def count(session: AsyncSession, statement) -> int:
    return int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
