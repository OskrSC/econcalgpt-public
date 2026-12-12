"""Normalize synthetic calendar batches and persist atomically."""

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any

from sqlalchemy import Engine

from mmis.domain.entities import (
    ConsensusForecast,
    EconomicEvent,
    EconomicRelease,
    ProviderObservation,
)
from mmis.domain.enums import Unit
from mmis.domain.value_objects import DateTimeUTC, EconomicValue
from mmis.infrastructure.catalogs.loader import Catalog
from mmis.infrastructure.catalogs.units import scale_value
from mmis.infrastructure.persistence.uow import SqlUnitOfWork
from mmis.infrastructure.providers.raw import RawPayloadStore
from mmis.infrastructure.providers.registry import FallbackStrategy, ProviderRegistry


def identity(*parts: str) -> str:
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def timestamp(value: str) -> DateTimeUTC:
    return DateTimeUTC(datetime.fromisoformat(value))


@dataclass(frozen=True)
class CalendarRecord:
    event: EconomicEvent
    forecast: ConsensusForecast
    release: EconomicRelease
    observation: ProviderObservation


class CatalogMapper:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.indicators = {i.code.value: i for i in catalog.indicators}

    def map(self, provider: str, row: dict[str, Any]) -> CalendarRecord:
        code = self.catalog.indicator_code(provider, row["country"], row["alias"])
        if code is None:
            raise ValueError("Unknown indicator alias")
        indicator = self.indicators[code]
        unit = Unit(row["unit"])
        if unit != indicator.unit:
            raise ValueError("Indicator unit mismatch")
        scheduled = timestamp(row["scheduled_at"])
        forecast_at = timestamp(row["forecast_at"])
        published = timestamp(row["published_at"])
        observed = timestamp(row["observed_at"])
        if forecast_at.value >= published.value:
            raise ValueError("Forecast is not point-in-time eligible")
        if not isinstance(row["reference_period"], str):
            raise TypeError("Reference period must be a string")
        if not row["reference_period"].strip():
            raise ValueError("Invalid reference period")
        period = row["reference_period"]
        event_id = identity("event", code, period, scheduled.value.isoformat())
        event = EconomicEvent(event_id, indicator.code, scheduled, period)

        def value(field: str) -> EconomicValue:
            raw = row[field]
            if not isinstance(raw, str):
                raise TypeError("Numeric values must be decimal strings")
            return scale_value(Decimal(raw), unit, row["scale"])

        forecast = ConsensusForecast(
            identity("forecast", event_id, provider, forecast_at.value.isoformat()),
            event_id,
            provider,
            value("forecast"),
            forecast_at,
        )
        release = EconomicRelease(
            identity("release", event_id, provider, "0"),
            event_id,
            provider,
            observed,
            actual=value("actual"),
            previous=value("previous"),
            published_at=published,
        )
        observation = ProviderObservation(
            identity("observation", release.id), provider, observed, event_id=event_id
        )
        return CalendarRecord(event, forecast, release, observation)


@dataclass(frozen=True)
class IngestionReport:
    provider: str
    received: int
    unique: int
    inserted: int
    unchanged: int
    dry_run: bool
    payload_hash: str


class IngestionService:
    def __init__(
        self,
        engine: Engine,
        registry: ProviderRegistry,
        mapper: CatalogMapper,
        raw_store: RawPayloadStore,
    ):
        self.engine = engine
        self.registry = registry
        self.mapper = mapper
        self.raw_store = raw_store

    def run(
        self,
        start: DateTimeUTC,
        end: DateTimeUTC,
        *,
        dry_run: bool = True,
        providers: tuple[str, ...] = ("demo",),
    ) -> IngestionReport:
        if providers != ("demo",):
            raise ValueError("Live ingestion disabled in phase 5")
        provider, payload = FallbackStrategy().fetch(
            self.registry.candidates(providers), start, end
        )
        rows = json.loads(payload)
        if not isinstance(rows, list):
            raise TypeError("Calendar payload must be an array")
        records: dict[str, CalendarRecord] = {}
        for row in rows:
            record = self.mapper.map(provider, row)
            if not start.value <= record.event.scheduled_at.value < end.value:
                raise ValueError("Event outside requested interval")
            previous = records.get(record.event.id)
            if previous is not None and previous != record:
                raise ValueError("Conflicting records in same batch")
            records[record.event.id] = record
        inserted = unchanged = 0
        # Raw archive is independent of SQL; no disk writes on dry run.
        digest = sha256(payload).hexdigest()
        with SqlUnitOfWork(self.engine) as uow:
            for record in records.values():
                for existing in (
                    uow.events.get(record.event.id),
                    uow.forecasts.get(record.forecast.id),
                    uow.releases.get(record.release.id),
                    uow.observations.get(record.observation.id),
                ):
                    # Each pair is constructed above; repositories enforce domain equality.
                    if existing is None:
                        inserted += 1
                    else:
                        unchanged += 1
                uow.events.add(record.event)
                uow.forecasts.add(record.forecast)
                uow.releases.add(record.release)
                uow.observations.add(record.observation)
            if not dry_run:
                self.raw_store.save(provider, payload)
                uow.commit()
        return IngestionReport(
            provider, len(rows), len(records), inserted, unchanged, dry_run, digest
        )
