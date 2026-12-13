"""Conservative as-of reconciliation; never overwrites source observations."""

from dataclasses import dataclass

from mmis.domain.value_objects import DateTimeUTC, EconomicValue
from mmis.infrastructure.providers.rest_calendar import CalendarRow


@dataclass(frozen=True)
class FieldProvenance:
    provider: str
    external_id: str
    observed: DateTimeUTC
    value: EconomicValue


@dataclass(frozen=True)
class FieldResult:
    selected: FieldProvenance | None
    candidates: tuple[FieldProvenance, ...]
    conflict: bool


@dataclass(frozen=True)
class CanonicalEvent:
    code: str
    scheduled: DateTimeUTC
    period: str | None
    sources: tuple[CalendarRow, ...]
    previous: FieldResult
    forecast: FieldResult
    actual: FieldResult


def reconcile(
    rows: tuple[CalendarRow, ...],
    cutoff: DateTimeUTC,
    priorities: tuple[str, ...] = ("mt5_calendar", "showmytrades", "forex_factory"),
) -> tuple[CanonicalEvent, ...]:
    if len(set(priorities)) != len(priorities):
        raise ValueError("Duplicate provider priority")
    eligible = [r for r in rows if r.observed.value <= cutoff.value]
    if len({r.mode for r in eligible}) > 1:
        raise ValueError("Cannot mix fixture and live records")
    latest: dict[tuple[str, str], CalendarRow] = {}
    seen: dict[tuple[str, str, DateTimeUTC], CalendarRow] = {}
    for row in eligible:
        observation_key = (row.provider, row.external_id, row.observed)
        if observation_key in seen and seen[observation_key] != row:
            raise ValueError("Conflicting observation at same timestamp")
        seen[observation_key] = row
        key = (row.provider, row.external_id)
        old = latest.get(key)
        if old is None or old.observed.value < row.observed.value:
            latest[key] = row
    groups: dict[tuple[str, DateTimeUTC, str | None], list[CalendarRow]] = {}
    for row in latest.values():
        # Missing period and uncertain schedule remain isolated, never guessed.
        if row.period is None or row.status != "scheduled":
            continue
        groups.setdefault((row.code, row.scheduled, row.period), []).append(row)
    rank = {name: i for i, name in enumerate(priorities)}

    def field(group: tuple[CalendarRow, ...], name: str) -> FieldResult:
        candidates = []
        for row in group:
            value: EconomicValue | None = getattr(row, name)
            if value is not None:
                candidates.append(
                    FieldProvenance(row.provider, row.external_id, row.observed, value)
                )
        choices = tuple(candidates)
        conflict = len({c.value for c in choices}) > 1
        # Disagreement blocks selection rather than hiding it behind priority.
        return FieldResult(choices[0] if choices and not conflict else None, choices, conflict)

    result = []
    for (code, scheduled, period), members in sorted(
        groups.items(), key=lambda item: (item[0][1].value, item[0][0], item[0][2] or "")
    ):
        # Multiple external IDs from one source may mean distinct releases.
        if len({r.provider for r in members}) != len(members):
            continue
        group = tuple(
            sorted(
                members, key=lambda r: (rank.get(r.provider, len(rank)), r.provider, r.external_id)
            )
        )
        result.append(
            CanonicalEvent(
                code,
                scheduled,
                period,
                group,
                field(group, "previous"),
                field(group, "forecast"),
                field(group, "actual"),
            )
        )
    return tuple(result)


def quality(rows: tuple[CalendarRow, ...], events: tuple[CanonicalEvent, ...]) -> dict[str, int]:
    matched = {r for event in events for r in event.sources}
    return {
        "observations": len(rows),
        "canonical_events": len(events),
        "unresolved_observations": len(set(rows) - matched),
        "conflicting_fields": sum(
            int(f.conflict) for e in events for f in (e.previous, e.forecast, e.actual)
        ),
        "missing_actual": sum(e.actual.selected is None for e in events),
    }
