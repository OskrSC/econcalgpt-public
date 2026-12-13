"""Explicit mapping and immutable snapshot ingestion; no inferred publication times."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Engine

from mmis.application.ingestion import identity
from mmis.domain.entities import (
    ConsensusForecast,
    EconomicEvent,
    EconomicRelease,
    ProviderObservation,
)
from mmis.domain.enums import Unit
from mmis.domain.value_objects import EconomicValue
from mmis.infrastructure.catalogs.loader import Catalog
from mmis.infrastructure.catalogs.units import scale_value
from mmis.infrastructure.persistence.uow import SqlUnitOfWork
from mmis.infrastructure.providers.mt5 import Snapshot, server_time


@dataclass(frozen=True)
class Mapping:
    target: str
    unit: str
    multiplier: str
    scale: str


def load_mapping(path: Path) -> dict[tuple[str, str], Mapping]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise TypeError("Mapping must be a list")
    result: dict[tuple[str, str], Mapping] = {}
    for row in rows:
        key = (row["country"], row["event_code"])
        if key in result or row["approved"] is not True:
            raise ValueError("Duplicate or unapproved mapping")
        result[key] = Mapping(row["target"], row["unit"], row["multiplier"], row["scale"])
    return result


@dataclass(frozen=True)
class Report:
    rows: int
    mapped: int
    skipped: int
    inserted: int
    dry_run: bool


def ingest(
    engine: Engine,
    catalog: Catalog,
    snapshot: Snapshot,
    mappings: dict[tuple[str, str], Mapping],
    zone: str,
    *,
    dry_run: bool = True,
) -> Report:
    if snapshot.mode != "fixture":
        raise ValueError("Live persistence disabled in phase 6")
    indicators = {i.code.value: i for i in catalog.indicators}
    inserted = mapped = skipped = 0
    provider = "mt5_calendar"
    with SqlUnitOfWork(engine) as uow:
        for row in snapshot.rows:
            mapping = mappings.get((row.country, row.code))
            if mapping is None or row.time_mode != "CALENDAR_TIMEMODE_DATETIME" or row.period <= 0:
                skipped += 1
                continue
            indicator = indicators[mapping.target]
            if indicator.country.value != row.country or (row.unit, row.multiplier) != (
                mapping.unit,
                mapping.multiplier,
            ):
                raise ValueError("MT5 mapping metadata mismatch")
            if indicator.unit == Unit.QUALITATIVE:
                skipped += 1
                continue
            scheduled = server_time(row.scheduled, zone)
            period = datetime.fromtimestamp(row.period, UTC).date().isoformat()
            event_id = identity("mt5", snapshot.mode, row.value_id)
            event = EconomicEvent(event_id, indicator.code, scheduled, period)
            if uow.events.get(event_id) is None:
                inserted += 1
            uow.events.add(event)
            mapped += 1

            assert mapping is not None
            mapping_scale: str = mapping.scale

            def value(
                raw: Decimal | None,
                scale: str = mapping_scale,
                unit: Unit = indicator.unit,
            ) -> EconomicValue | None:
                return None if raw is None else scale_value(raw, unit, scale)

            forecast = value(row.forecast)
            actual = value(row.actual)
            previous = value(row.previous)
            revised = value(row.revised_previous)
            captured = snapshot.captured
            # Snapshot timestamp is when the provider was read, not when consensus was published.
            if forecast is not None:
                f = ConsensusForecast(
                    identity("mt5-forecast", event_id, captured.value.isoformat()),
                    event_id,
                    provider,
                    forecast,
                    captured,
                )
                if uow.forecasts.get(f.id) is None:
                    inserted += 1
                uow.forecasts.add(f)
            if actual is not None:
                history = uow.releases.history(event_id)
                last = history[-1] if history else None
                if last is not None and captured.value < last.observed_at.value:
                    raise ValueError("Out-of-order MT5 release snapshot")
                if last is None or (last.actual, last.previous, last.previous_revised) != (
                    actual,
                    previous,
                    revised,
                ):
                    if last is not None and captured == last.observed_at:
                        raise ValueError("Conflicting release in same snapshot time")
                    revision = 0 if last is None else last.revision + 1
                    release = EconomicRelease(
                        identity("mt5-release", event_id, str(revision)),
                        event_id,
                        provider,
                        captured,
                        actual,
                        previous,
                        revised,
                        revision=revision,
                        supersedes_id=last.id if last else None,
                    )
                    uow.releases.add(release)
                    inserted += 1
            obs = ProviderObservation(
                identity("mt5-observation", event_id, captured.value.isoformat()),
                provider,
                captured,
                event_id=event_id,
            )
            if uow.observations.get(obs.id) is None:
                inserted += 1
            uow.observations.add(obs)
        if not dry_run:
            uow.commit()
    return Report(len(snapshot.rows), mapped, skipped, inserted, dry_run)
