"""Translate MT5 snapshot to the reconciliation model without SQL writes."""

from datetime import UTC, datetime

from mmis.application.mt5_ingestion import Mapping
from mmis.domain.value_objects import EconomicValue
from mmis.infrastructure.catalogs.loader import Catalog
from mmis.infrastructure.catalogs.units import scale_value
from mmis.infrastructure.providers.mt5 import Snapshot, server_time
from mmis.infrastructure.providers.rest_calendar import CalendarBatch, CalendarRow


def normalize_mt5(
    snapshot: Snapshot, catalog: Catalog, mappings: dict[tuple[str, str], Mapping], zone: str
) -> CalendarBatch:
    indicators = {i.code.value: i for i in catalog.indicators}
    rows = []
    skipped = 0
    for row in snapshot.rows:
        mapping = mappings.get((row.country, row.code))
        if mapping is None or row.period <= 0 or row.time_mode != "CALENDAR_TIMEMODE_DATETIME":
            skipped += 1
            continue
        indicator = indicators[mapping.target]
        if indicator.country.value != row.country or (row.unit, row.multiplier) != (
            mapping.unit,
            mapping.multiplier,
        ):
            raise ValueError("MT5 mapping metadata mismatch")
        # Only monthly reference periods are supported in this initial cross-source view.
        if indicator.frequency.value != "monthly":
            skipped += 1
            continue
        values: list[EconomicValue | None] = []
        for raw in (row.previous, row.forecast, row.actual):
            values.append(None if raw is None else scale_value(raw, indicator.unit, mapping.scale))
        rows.append(
            CalendarRow(
                "mt5_calendar",
                row.value_id,
                mapping.target,
                server_time(row.scheduled, zone),
                snapshot.captured,
                datetime.fromtimestamp(row.period, UTC).strftime("%Y-%m"),
                values[0],
                values[1],
                values[2],
                mode=snapshot.mode,
            )
        )
    return CalendarBatch(tuple(rows), skipped)
