"""Offline view models; never convert calendar snapshots into publication evidence."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from mmis.application.calendar_reconciliation import CanonicalEvent, FieldResult, quality, reconcile
from mmis.application.impact_engine import (
    ImpactReport,
    MacroContext,
    MacroRegime,
    RuleRegistry,
    assess,
    load_rules,
)
from mmis.application.mt5_calendar_view import normalize_mt5
from mmis.application.mt5_ingestion import load_mapping
from mmis.application.official_verification import Verification, verify
from mmis.application.provider_quality import (
    LatencySample,
    ProviderMetrics,
    QualityPolicy,
    rank_providers,
)
from mmis.application.surprise_engine import Evidence, SurprisePolicy, SurpriseReport, analyze
from mmis.domain.entities import ConsensusForecast, EconomicEvent, EconomicRelease
from mmis.domain.enums import Unit
from mmis.domain.value_objects import DateTimeUTC, EconomicValue, IndicatorCode
from mmis.infrastructure.catalogs.loader import Catalog, load_catalog
from mmis.infrastructure.providers.mt5 import parse_snapshot
from mmis.infrastructure.providers.official import load_specs, normalize_series
from mmis.infrastructure.providers.rest_calendar import (
    CalendarRow,
    load_aliases,
    parse_calendar,
    stamp,
)


@dataclass(frozen=True)
class DashboardData:
    catalog: Catalog
    registry: RuleRegistry
    events: tuple[CanonicalEvent, ...]
    unresolved: tuple[CalendarRow, ...]
    counts: dict[str, int]
    calendar_cutoff: DateTimeUTC
    official_cutoff: DateTimeUTC
    verification: tuple[Verification, ...]
    surprises: tuple[SurpriseReport, ...]
    ranking: tuple[tuple[ProviderMetrics, Decimal | None], ...]


def synthetic_evidence(
    code: str, unit: Unit, actual: Decimal, forecast: Decimal, published: datetime, identity: str
) -> Evidence:
    event = EconomicEvent(
        identity, IndicatorCode(code), DateTimeUTC(published), "synthetic-" + identity
    )
    release = EconomicRelease(
        "r-" + identity,
        identity,
        "demo",
        DateTimeUTC(published + timedelta(seconds=1)),
        EconomicValue(actual, unit),
        published_at=DateTimeUTC(published),
    )
    consensus = ConsensusForecast(
        "f-" + identity,
        identity,
        "demo",
        EconomicValue(forecast, unit),
        DateTimeUTC(published - timedelta(minutes=5)),
    )
    return Evidence(event, release, (consensus,))


def surprise_examples() -> tuple[SurpriseReport, ...]:
    origin = datetime(2026, 1, 9, 13, 30, tzinfo=UTC)
    history = tuple(
        synthetic_evidence(
            "US_NFP",
            Unit.COUNT,
            Decimal(175000 + ((n % 5) - 2) * 10000),
            Decimal(175000),
            origin + timedelta(days=n * 30),
            f"nfp-{n}",
        )
        for n in range(-20, 0)
    )
    cases = (
        synthetic_evidence("US_NFP", Unit.COUNT, Decimal(225000), Decimal(175000), origin, "nfp"),
        synthetic_evidence(
            "US_CPI_MOM",
            Unit.PERCENT,
            Decimal("0.5"),
            Decimal("0.3"),
            origin + timedelta(days=5),
            "cpi",
        ),
        synthetic_evidence(
            "US_CRUDE_STOCK",
            Unit.BARREL,
            Decimal(-2500000),
            Decimal(-800000),
            origin + timedelta(days=6),
            "crude",
        ),
    )
    return tuple(
        analyze(
            case,
            history if case.event.id == "nfp" else (),
            DateTimeUTC(case.release.observed_at.value + timedelta(seconds=1)),
            SurprisePolicy(("demo",)),
        )
        for case in cases
    )


def quality_examples() -> tuple[tuple[ProviderMetrics, Decimal | None], ...]:
    origin = datetime(2026, 1, 9, 13, 30, tzinfo=UTC)
    samples = []
    for provider, delay in (("mt5_calendar", 2), ("showmytrades", 20)):
        for i in range(6):
            published = origin + timedelta(days=i)
            observed = published + timedelta(seconds=delay + i)
            samples.append(
                LatencySample(
                    f"{provider}-{i}",
                    provider,
                    f"event-{i}",
                    "fixture",
                    "success",
                    DateTimeUTC(published),
                    DateTimeUTC(observed),
                    http_ms=Decimal(100),
                    normalized=DateTimeUTC(observed + timedelta(milliseconds=10)),
                    persisted=DateTimeUTC(observed + timedelta(milliseconds=20)),
                    published=DateTimeUTC(published),
                    publication_evidence="synthetic clock",
                    detected_actual=True,
                    expected_fields=3,
                    present_fields=3,
                    snapshot_match=True,
                )
            )
    return rank_providers(tuple(samples), "fixture", stamp("2026-02-01T00:00:00Z"), QualityPolicy())


def load_dashboard(root: Path) -> DashboardData:
    catalog = load_catalog(root / "config/catalogs")
    registry = load_rules(root / "config/impact/rules.json", catalog)
    cutoff = stamp("2026-01-09T14:00:00Z")
    aliases = load_aliases(root / "config/rest/fixture_mapping.json")
    fixtures = root / "data/fixtures"
    smt = parse_calendar(
        (fixtures / "smt_phase7.json").read_bytes(), "showmytrades", catalog, aliases, cutoff
    )
    ff = parse_calendar(
        (fixtures / "ff_phase7.json").read_bytes(), "forex_factory", catalog, aliases, cutoff
    )
    mt5 = normalize_mt5(
        parse_snapshot((fixtures / "mt5_phase6.tsv").read_bytes()),
        catalog,
        load_mapping(root / "config/mt5/fixture_mapping.json"),
        "UTC",
    )
    rows = smt.rows + ff.rows + mt5.rows
    events = reconcile(rows, cutoff)
    unresolved = tuple(r for r in rows if not any(r in e.sources for e in events))
    official_cutoff = stamp("2026-01-12T15:00:00Z")
    specs = load_specs(root / "config/official/series.json")
    observations = tuple(
        row
        for path in sorted((fixtures / "official").glob("*.json"))
        for row in normalize_series(path.read_bytes(), specs[path.stem], official_cutoff)
    )
    return DashboardData(
        catalog,
        registry,
        events,
        unresolved,
        quality(rows, events),
        cutoff,
        official_cutoff,
        tuple(verify(e, observations, official_cutoff) for e in events),
        surprise_examples(),
        quality_examples(),
    )


def field_text(field: FieldResult) -> str:
    if field.conflict:
        return "Conflicto"
    if field.selected is None:
        return "N/D"
    return format(field.selected.value.value, "f")


def filter_events(
    data: DashboardData,
    zone: str,
    start: date,
    end: date,
    countries: tuple[str, ...] = (),
    currencies: tuple[str, ...] = (),
    importance: tuple[str, ...] = (),
    query: str = "",
) -> tuple[CanonicalEvent, ...]:
    if start > end:
        raise ValueError("Intervalo de fechas inválido")
    tz = ZoneInfo(zone)
    indicators = {i.code.value: i for i in data.catalog.indicators}
    return tuple(
        e
        for e in data.events
        if start <= e.scheduled.value.astimezone(tz).date() <= end
        and (not countries or indicators[e.code].country.value in countries)
        and (not currencies or indicators[e.code].currency.value in currencies)
        and (not importance or indicators[e.code].importance.value in importance)
        and query.casefold().strip() in (e.code + " " + indicators[e.code].name_es).casefold()
    )


def impact_example(
    data: DashboardData, report: SurpriseReport, regime: MacroRegime, symbols: tuple[str, ...]
) -> ImpactReport:
    if report not in data.surprises:
        raise ValueError("Escenario ajeno al conjunto sintético")
    context = MacroContext(regime, report.cutoff, "Supuesto explícito de demostración")
    return assess(report, context, symbols, data.registry, report.cutoff)
