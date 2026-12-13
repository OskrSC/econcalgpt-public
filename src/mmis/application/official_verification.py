"""Contrast series snapshots without claiming initial-release verification."""

from dataclasses import dataclass

from mmis.application.calendar_reconciliation import CanonicalEvent
from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.providers.official import OfficialObservation


@dataclass(frozen=True)
class Verification:
    code: str
    period: str | None
    status: str
    evidence: tuple[OfficialObservation, ...]


def history(
    rows: tuple[OfficialObservation, ...], cutoff: DateTimeUTC
) -> tuple[OfficialObservation, ...]:
    eligible = [r for r in rows if r.observed.value <= cutoff.value]
    if len({r.mode for r in eligible}) > 1:
        raise ValueError("Cannot mix live and fixture")
    seen: dict[tuple[str, str, str, str, DateTimeUTC], OfficialObservation] = {}
    for row in eligible:
        key = (row.spec.provider, row.spec.series, row.spec.code, row.period, row.observed)
        if key in seen and seen[key] != row:
            raise ValueError("Conflicting official snapshot")
        seen[key] = row
    return tuple(
        sorted(
            seen.values(),
            key=lambda r: (r.spec.code, r.period, r.spec.provider, r.spec.series, r.observed.value),
        )
    )


def verify(
    event: CanonicalEvent, rows: tuple[OfficialObservation, ...], cutoff: DateTimeUTC
) -> Verification:
    if any(r.observed.value > cutoff.value for r in event.sources):
        raise ValueError("Calendar event exceeds cutoff")
    modes = {r.mode for r in event.sources}
    latest: dict[tuple[str, str], OfficialObservation] = {}
    for row in history(rows, cutoff):
        if row.mode not in modes:
            raise ValueError("Calendar and official mode mismatch")
        if row.spec.code == event.code and row.period == event.period:
            latest[(row.spec.provider, row.spec.series)] = row
    evidence = tuple(latest.values())
    selected = event.actual.selected
    if event.actual.conflict:
        status = "CALENDAR_CONFLICT"
    elif selected is None:
        status = "PENDING"
    elif not evidence:
        status = "UNVERIFIED"
    elif any(row.value.unit != selected.value.unit for row in evidence):
        status = "UNIT_MISMATCH"
    elif all(row.value == selected.value for row in evidence):
        status = "SNAPSHOT_MATCH"
    else:
        status = "SNAPSHOT_DIFFERENCE"
    return Verification(event.code, event.period, status, evidence)
