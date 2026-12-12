"""Hypothetical scenarios only: never eligible for live alerts or persistence."""

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext

from mmis.application.domain_dto import to_json
from mmis.application.impact_engine import (
    CombinedImpact,
    ImpactReport,
    MacroContext,
    MacroRegime,
    RuleRegistry,
    assess,
    combine,
)
from mmis.application.surprise_engine import Evidence, SurprisePolicy, analyze
from mmis.domain.entities import ConsensusForecast, EconomicEvent, EconomicRelease
from mmis.domain.enums import Unit
from mmis.domain.value_objects import DateTimeUTC, EconomicValue, IndicatorCode
from mmis.infrastructure.catalogs.loader import Catalog

D = Decimal
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class ScenarioDefinition:
    code: str
    forecast: Decimal
    shock: Decimal

    def __post_init__(self) -> None:
        for value in (self.forecast, self.shock):
            if not isinstance(value, Decimal) or not value.is_finite():
                raise ValueError("Se requieren decimales finitos")
            with localcontext() as ctx:
                ctx.prec = 50
                if abs(value) > D("1e15") or value != value.quantize(D("0.00000001")):
                    raise ValueError("Valor fuera de límites del laboratorio")
        if self.shock <= 0:
            raise ValueError("La magnitud debe ser positiva")


@dataclass(frozen=True)
class ScenarioCase:
    name: str
    regime: MacroRegime
    reports: tuple[ImpactReport, ...]
    combined: tuple[CombinedImpact, ...]


@dataclass(frozen=True)
class ScenarioReport:
    definitions: tuple[ScenarioDefinition, ...]
    symbols: tuple[str, ...]
    regimes: tuple[MacroRegime, ...]
    cases: tuple[ScenarioCase, ...]
    rule_version: str
    rule_digest: str
    mode: str = "hypothetical"


def simulate(
    definitions: tuple[ScenarioDefinition, ...],
    symbols: tuple[str, ...],
    regimes: tuple[MacroRegime, ...],
    catalog: Catalog,
    registry: RuleRegistry,
) -> ScenarioReport:
    """Three joint shocks per regime; not a Cartesian product or probability model."""
    codes = {item.code: item for item in definitions}
    if not 1 <= len(definitions) <= 5 or len(codes) != len(definitions):
        raise ValueError("Seleccione entre uno y cinco indicadores distintos")
    if not 1 <= len(symbols) <= 33 or len(set(symbols)) != len(symbols):
        raise ValueError("Seleccione entre uno y 33 activos distintos")
    if (
        not regimes
        or len(set(regimes)) != len(regimes)
        or any(not isinstance(r, MacroRegime) for r in regimes)
    ):
        raise ValueError("Regímenes inválidos")
    indicators = {i.code.value: i for i in catalog.indicators}
    covered = {r.code for r in registry.rules}
    if not set(codes) <= covered or not set(codes) <= set(indicators):
        raise ValueError("Indicador no cubierto por reglas")
    if not set(symbols) <= set(registry.symbols):
        raise ValueError("Activo desconocido")
    cutoff = DateTimeUTC(EPOCH + timedelta(seconds=2))
    cases = []
    with localcontext() as ctx:
        ctx.prec = 50
        for name, sign in (("below", -1), ("in_line", 0), ("above", 1)):
            evidence = []
            for item in definitions:
                unit = indicators[item.code].unit
                actual = item.forecast + sign * item.shock
                if item.code == "US_UNEMPLOYMENT" and not 0 <= actual <= 100:
                    raise ValueError("Desempleo hipotético fuera de 0–100%")
                if unit == Unit.QUALITATIVE:
                    raise ValueError("Indicador no numérico")
                identity = (
                    "scenario-"
                    + hashlib.sha256(to_json((item, name)).encode("utf-8")).hexdigest()[:24]
                )
                event = EconomicEvent(
                    identity,
                    IndicatorCode(item.code),
                    DateTimeUTC(EPOCH),
                    "hypothetical-" + identity,
                )
                release = EconomicRelease(
                    "r-" + identity,
                    identity,
                    "demo",
                    DateTimeUTC(EPOCH + timedelta(seconds=1)),
                    EconomicValue(actual, unit),
                    published_at=DateTimeUTC(EPOCH),
                )
                forecast = ConsensusForecast(
                    "f-" + identity,
                    identity,
                    "demo",
                    EconomicValue(item.forecast, unit),
                    DateTimeUTC(EPOCH - timedelta(minutes=5)),
                )
                evidence.append(Evidence(event, release, (forecast,)))
            surprises = tuple(analyze(e, (), cutoff, SurprisePolicy(("demo",))) for e in evidence)
            for regime in regimes:
                context = MacroContext(regime, cutoff, "Escenario hipotético; no publicación real")
                reports = tuple(assess(s, context, symbols, registry, cutoff) for s in surprises)
                cases.append(ScenarioCase(name, regime, reports, combine(reports)))
    return ScenarioReport(
        definitions, symbols, regimes, tuple(cases), registry.version, registry.digest
    )


def export_json(report: ScenarioReport) -> str:
    return to_json(report)


def export_csv(report: ScenarioReport) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "mode",
            "case",
            "regime",
            "indicator",
            "symbol",
            "actual",
            "forecast",
            "difference",
            "unit",
            "direction",
            "rule_digest",
        )
    )
    for case in report.cases:
        for impact in case.reports:
            s = impact.surprise
            assert (
                s.release.actual is not None and s.forecast is not None and s.difference is not None
            )
            for asset in impact.impacts:
                writer.writerow(
                    (
                        report.mode,
                        case.name,
                        case.regime.value,
                        s.code,
                        asset.symbol,
                        s.release.actual.value,
                        s.forecast.value.value,
                        s.difference.value,
                        s.difference.unit.value,
                        asset.direction.value,
                        report.rule_digest,
                    )
                )
    return output.getvalue()
