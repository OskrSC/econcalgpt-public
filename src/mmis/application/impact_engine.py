"""Conditional macro hypotheses, not calibrated forecasts or trading instructions."""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from mmis.application.surprise_engine import SurpriseReport
from mmis.domain.enums import ImpactDirection, SurpriseDirection
from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.catalogs.loader import Catalog


class MacroRegime(StrEnum):
    UNKNOWN = "unknown"
    INFLATION = "inflation_dominant"
    GROWTH = "growth_dominant"


@dataclass(frozen=True)
class MacroContext:
    regime: MacroRegime
    observed: DateTimeUTC
    evidence: str
    mode: str = "fixture"

    def __post_init__(self) -> None:
        if not self.evidence.strip() or self.mode not in ("fixture", "live"):
            raise ValueError("Invalid context evidence or mode")


@dataclass(frozen=True)
class ImpactRule:
    code: str
    symbol: str
    regime: MacroRegime
    above: ImpactDirection
    below: ImpactDirection
    mechanism_es: str


@dataclass(frozen=True)
class RuleRegistry:
    version: str
    digest: str
    rules: tuple[ImpactRule, ...]
    symbols: tuple[str, ...]


def load_rules(path: Path, catalog: Catalog) -> RuleRegistry:
    raw = path.read_bytes()
    obj = json.loads(raw)
    version = obj["version"]
    if not isinstance(version, str) or not version.strip():
        raise ValueError("Missing rule version")
    symbols = tuple(sorted(a.symbol.value for a in catalog.assets))
    codes = {i.code.value for i in catalog.indicators}
    rules = []
    seen = set()
    for row in obj["rules"]:
        rule = ImpactRule(
            row["code"],
            row["symbol"],
            MacroRegime(row["regime"]),
            ImpactDirection(row["above"]),
            ImpactDirection(row["below"]),
            row["mechanism_es"],
        )
        key = (rule.code, rule.symbol, rule.regime)
        if (
            key in seen
            or rule.code not in codes
            or rule.symbol not in symbols
            or not rule.mechanism_es.strip()
        ):
            raise ValueError("Duplicate or invalid rule reference")
        seen.add(key)
        rules.append(rule)
    return RuleRegistry(version, hashlib.sha256(raw).hexdigest(), tuple(rules), symbols)


@dataclass(frozen=True)
class AssetImpact:
    symbol: str
    direction: ImpactDirection
    magnitude: str
    evidence_level: str
    explanation_es: str
    rule: ImpactRule | None = None


@dataclass(frozen=True)
class ImpactReport:
    surprise: SurpriseReport
    context: MacroContext
    assessed_at: DateTimeUTC
    rule_version: str
    rule_digest: str
    impacts: tuple[AssetImpact, ...]


def assess(
    report: SurpriseReport,
    context: MacroContext,
    symbols: tuple[str, ...],
    registry: RuleRegistry,
    cutoff: DateTimeUTC,
) -> ImpactReport:
    if report.mode != context.mode:
        raise ValueError("Cannot mix modes")
    if (
        report.cutoff.value > cutoff.value
        or context.observed.value > cutoff.value
        or report.release.observed_at.value > cutoff.value
    ):
        raise ValueError("Future evidence")
    if (
        not symbols
        or len(set(symbols)) != len(symbols)
        or not set(symbols) <= set(registry.symbols)
    ):
        raise ValueError("Invalid asset selection")
    rules = {(r.code, r.symbol, r.regime): r for r in registry.rules}
    results = []
    for symbol in symbols:
        rule = rules.get((report.code, symbol, context.regime))
        direction = ImpactDirection.UNKNOWN
        explanation = "No existe una sorpresa original elegible."
        level = "insufficient"
        magnitude = "unknown"
        if (
            report.status == "calculated"
            and report.difference is not None
            and report.forecast is not None
            and report.release.published_at is not None
            and report.release.revision == 0
            and report.direction != SurpriseDirection.UNKNOWN
        ):
            magnitude = report.magnitude
            level = "conditional"
            if report.direction == SurpriseDirection.IN_LINE:
                direction = ImpactDirection.NEUTRAL
                explanation = "Sin sorpresa numérica; no implica ausencia de reacción del mercado."
            elif rule is None:
                direction = ImpactDirection.CONTEXTUAL
                explanation = "Sin regla aplicable al régimen y activo; no se infiere dirección."
            else:
                direction = (
                    rule.above if report.direction == SurpriseDirection.ABOVE else rule.below
                )
                explanation = (
                    f"{report.code}: sorpresa {report.direction.value}. "
                    f"{rule.mechanism_es} Hipótesis condicionada, no pronóstico de precio."
                )
        results.append(AssetImpact(symbol, direction, magnitude, level, explanation, rule))
    return ImpactReport(report, context, cutoff, registry.version, registry.digest, tuple(results))


@dataclass(frozen=True)
class CombinedImpact:
    symbol: str
    direction: ImpactDirection
    event_ids: tuple[str, ...]
    explanation_es: str


def combine(reports: tuple[ImpactReport, ...]) -> tuple[CombinedImpact, ...]:
    """Conservative combination; no averaging or double counting correlated releases."""
    if not reports:
        return ()
    first = reports[0]
    ids = tuple(sorted(r.surprise.event_id for r in reports))
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate event")
    publication = first.surprise.release.published_at
    if publication is None or any(
        r.context != first.context
        or r.assessed_at != first.assessed_at
        or r.rule_digest != first.rule_digest
        or r.surprise.mode != first.surprise.mode
        or r.surprise.release.published_at != publication
        or {a.symbol for a in r.impacts} != {a.symbol for a in first.impacts}
        for r in reports
    ):
        raise ValueError("Incompatible simultaneous reports")
    combined = []
    for symbol in sorted(a.symbol for a in first.impacts):
        directions = {a.direction for r in reports for a in r.impacts if a.symbol == symbol}
        if ImpactDirection.UNKNOWN in directions:
            direction = ImpactDirection.UNKNOWN
        elif ImpactDirection.CONTEXTUAL in directions or (
            ImpactDirection.BULLISH in directions and ImpactDirection.BEARISH in directions
        ):
            direction = ImpactDirection.CONTEXTUAL
        else:
            nonneutral = directions - {ImpactDirection.NEUTRAL}
            direction = next(iter(nonneutral), ImpactDirection.NEUTRAL)
        combined.append(
            CombinedImpact(
                symbol,
                direction,
                ids,
                "Evaluación conjunta conservadora; no suma intensidades ni probabilidades.",
            )
        )
    return tuple(combined)
