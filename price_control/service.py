from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .analysis import Analysis, analyze
from .features import (
    build_timeline,
    position_kind,
    priority_reasons,
    select_priority,
    visible_group,
)
from .features import heatmap as build_heatmap
from .inputs import Dataset, parse_sources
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
from .storage import Batch, Check, CheckEvent, ImportIssue, SourceRow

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


def encode(value):
    return jsonable_encoder(value, custom_encoder={Decimal: lambda amount: format(amount, "f")})


def fingerprint(
    sources: FingerprintSources,
    timezone: str,
    cutoff: datetime | None,
    print_delay_minutes: int,
) -> str:
    digest = sha256()
    args = [
        timezone,
        str(print_delay_minutes),
        cutoff.astimezone(UTC).isoformat() if cutoff else "",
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
) -> tuple[Dataset, Analysis]:
    dataset = parse_sources(sources, timezone)
    return dataset, analyze(dataset, as_of=as_of, print_delay_minutes=print_delay_minutes)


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
    for kind, time_field in SOURCES.items():
        session.add_all(
            SourceRow(
                batch_id=batch.id,
                kind=kind,
                row_number=row.row_number,
                store_id=row.store_id,
                product_id=row.product_id,
                occurred_at=getattr(row, time_field),
                data=encode(asdict(row)),
            )
            for row in getattr(dataset, kind)
        )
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
    for finding in result.findings:
        values = asdict(finding)
        check = {field: values.pop(field) for field in fields}
        session.add(Check(batch_id=batch.id, detected_at=now, evidence=encode(values), **check))
    await session.flush()
    return batch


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
        if (
            (row.kind == "labels" and row.row_number == check.label_row)
            or (row.kind == "cash_prices" and row.row_number == check.cash_row)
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
    checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
    rows = await session.scalars(select(SourceRow).where(SourceRow.batch_id == batch.id))
    moments: dict[str, list] = {}
    for row in rows:
        moments.setdefault(row.store_id, []).append(row.occurred_at)
    return Heatmap.model_validate(
        build_heatmap(checks, moments, timezone=batch.timezone, as_of=batch.as_of)
    )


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


async def compare_batches(session: AsyncSession, previous: Batch, current: Batch) -> CompareResult:
    old = await _batch_states(session, previous)
    new = await _batch_states(session, current)
    groups = {"appeared": [], "repeating": [], "aligned": [], "insufficient": []}
    for key in sorted(set(old) | set(new)):
        before = old.get(key)
        after = new.get(key)
        group = visible_group(
            None if before is None else before["kind"],
            "insufficient" if after is None else after["kind"],
        )
        if group is None:
            continue
        item = CompareItem(
            store_id=key[0],
            product_id=key[1],
            previous_label=None if before is None else before["label"],
            previous_cash=None if before is None else before["cash"],
            current_label=None if after is None else after["label"],
            current_cash=None if after is None else after["cash"],
            previous_check_id=None if before is None else before["check_id"],
            previous_status=None if before is None else before["status"],
        )
        groups[group].append(item)
    return CompareResult(previous_batch_id=previous.id, current_batch_id=current.id, **groups)


async def summary(session: AsyncSession, batch: Batch) -> Summary:
    checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
    return summarize(batch, checks)


async def count(session: AsyncSession, statement) -> int:
    return int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
