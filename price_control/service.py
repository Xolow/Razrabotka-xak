from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .analysis import Analysis, analyze
from .inputs import Dataset, parse_sources
from .schemas import AuditEvent, CheckDetail, CheckResult, Measures, StoreMeasures, Summary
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


async def save_batch(
    session: AsyncSession,
    *,
    key: str,
    dataset: Dataset,
    result: Analysis,
    timezone: str,
    print_delay_minutes: int,
) -> tuple[Batch, bool]:
    now = datetime.now(UTC)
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
    try:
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
    inputs: dict[str, list[dict]] = {kind: [] for kind in SOURCES}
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
    return CheckDetail(
        **CheckResult.model_validate(check).model_dump(exclude={"cash_minus_label"}),
        inputs=inputs,
        history=[AuditEvent.model_validate(event) for event in history],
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


def measure(checks: list[Check], data: dict[str, int]) -> Measures:
    counts = Counter(row.status for row in checks)
    confirmed = counts["confirmed"] + counts["resolved"]
    evaluated = confirmed + counts["dismissed"]
    minutes = [
        (row.resolved_at - row.detected_at).total_seconds() / 60
        for row in checks
        if row.status == "resolved" and row.resolved_at is not None
    ]
    promo = data.get("promo_positions", 0)
    mismatches = data.get("promo_mismatches", 0)
    return Measures(
        potential_discrepancies=sum("price_difference" in row.reason_codes for row in checks),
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


async def summary(session: AsyncSession, batch: Batch) -> Summary:
    checks = list(await session.scalars(select(Check).where(Check.batch_id == batch.id)))
    return summarize(batch, checks)


async def count(session: AsyncSession, statement) -> int:
    return int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
