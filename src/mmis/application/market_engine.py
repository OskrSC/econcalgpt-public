"""Point-in-time snapshots and descriptive reactions, without causal inference."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Engine

from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.persistence.repositories import quote_key
from mmis.infrastructure.persistence.uow import SqlUnitOfWork
from mmis.infrastructure.providers.market import QuoteObservation


def eligible(
    rows: tuple[QuoteObservation, ...], cutoff: DateTimeUTC, mode: str
) -> tuple[QuoteObservation, ...]:
    if mode not in {"fixture", "live"} or any(r.mapping.mode != mode for r in rows):
        raise ValueError("Mixed or invalid mode")
    unique: dict[str, QuoteObservation] = {}
    for row in rows:
        if row.quote.observed_at.value > cutoff.value:
            continue
        key = quote_key(row.quote)
        if key in unique and unique[key] != row:
            raise ValueError("Conflicting quote")
        unique[key] = row
    return tuple(
        sorted(
            unique.values(),
            key=lambda r: (r.quote.quoted_at.value, r.quote.observed_at.value, quote_key(r.quote)),
        )
    )


def snapshot(
    rows: tuple[QuoteObservation, ...],
    cutoff: DateTimeUTC,
    *,
    mode: str = "fixture",
    max_age: int = 60,
) -> tuple[QuoteObservation, ...]:
    if max_age <= 0:
        raise ValueError("Positive age required")
    latest: dict[tuple[str, str, str, str, str], QuoteObservation] = {}
    for row in eligible(rows, cutoff, mode):
        q, m = row.quote, row.mapping
        if (cutoff.value - q.quoted_at.value).total_seconds() <= max_age:
            latest[(m.provider, m.symbol, m.external, m.venue, m.kind)] = row
    return tuple(latest[k] for k in sorted(latest))


def return_percent(before: QuoteObservation, after: QuoteObservation) -> Decimal:
    if (
        before.mapping != after.mapping
        or before.quote.quoted_at.value >= after.quote.quoted_at.value
    ):
        raise ValueError("Comparable chronological observations required")
    return (after.quote.price / before.quote.price - 1) * 100


@dataclass(frozen=True)
class Reaction:
    before: QuoteObservation | None
    after: QuoteObservation | None
    percent: Decimal | None
    status: str


def reaction(
    rows: tuple[QuoteObservation, ...],
    published: DateTimeUTC,
    cutoff: DateTimeUTC,
    *,
    horizon: int = 300,
    tolerance: int = 30,
    mode: str = "fixture",
) -> Reaction:
    from datetime import timedelta

    if horizon <= 0 or tolerance <= 0 or published.value > cutoff.value:
        raise ValueError("Invalid reaction window")
    if any(r.mapping.kind != "tick_mid" for r in rows) or len({r.mapping for r in rows}) > 1:
        raise ValueError("One comparable tick series required")
    valid = eligible(rows, cutoff, mode)
    target = published.value + timedelta(seconds=horizon)
    pre = [
        r
        for r in valid
        if 0 < (published.value - r.quote.quoted_at.value).total_seconds() <= tolerance
        and r.quote.observed_at.value < published.value
    ]
    post = [
        r for r in valid if 0 <= (r.quote.quoted_at.value - target).total_seconds() <= tolerance
    ]
    before = pre[-1] if pre else None
    after = post[0] if post else None
    if cutoff.value < target or before is None or after is None:
        return Reaction(before, after, None, "insufficient")
    return Reaction(before, after, return_percent(before, after), "observed")


def persist_fixture(
    engine: Engine, rows: tuple[QuoteObservation, ...], *, dry_run: bool = True
) -> dict[str, int]:
    # Domain storage has no mode or price-kind fields; only temporary fixture DBs are supported.
    if any(r.mapping.mode != "fixture" for r in rows):
        raise ValueError("Live persistence disabled")
    counts = {"inserted": 0, "unchanged": 0}
    with SqlUnitOfWork(engine) as uow:
        for row in rows:
            q = row.quote
            existing = uow.quotes.get(quote_key(q))
            if existing is None:
                uow.quotes.add(q)
                counts["inserted"] += 1
            elif existing == q:
                counts["unchanged"] += 1
            else:
                raise ValueError("Conflicting stored quote")
        if not dry_run:
            uow.commit()
    return counts
