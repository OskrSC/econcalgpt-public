"""Quality metrics for comparable acquisition opportunities, not provider promises."""

from dataclasses import dataclass
from decimal import Decimal
from math import ceil
from statistics import median
from typing import Literal

from mmis.domain.value_objects import DateTimeUTC

Mode = Literal["fixture", "live"]
Outcome = Literal["success", "error", "quota", "skipped"]
D = Decimal


def elapsed_ms(start: DateTimeUTC, end: DateTimeUTC) -> Decimal:
    delta = end.value - start.value
    return D(delta.days * 86400 + delta.seconds) * 1000 + D(delta.microseconds) / 1000


@dataclass(frozen=True)
class LatencySample:
    sample_id: str
    provider: str
    opportunity: str
    mode: Mode
    outcome: Outcome
    started: DateTimeUTC
    observed: DateTimeUTC
    http_ms: Decimal | None = None
    normalized: DateTimeUTC | None = None
    persisted: DateTimeUTC | None = None
    published: DateTimeUTC | None = None
    publication_evidence: str | None = None
    detected_actual: bool = False
    expected_fields: int = 0
    present_fields: int = 0
    snapshot_match: bool | None = None

    def __post_init__(self) -> None:
        if not all(x.strip() for x in (self.sample_id, self.provider, self.opportunity)):
            raise ValueError("Missing sample identity")
        if self.mode not in ("fixture", "live") or self.outcome not in (
            "success",
            "error",
            "quota",
            "skipped",
        ):
            raise ValueError("Invalid mode or outcome")
        if self.observed.value < self.started.value:
            raise ValueError("Invalid observation chronology")
        if self.http_ms is not None and (not self.http_ms.is_finite() or self.http_ms < 0):
            raise ValueError("Invalid HTTP duration")
        if not 0 <= self.present_fields <= self.expected_fields:
            raise ValueError("Invalid field counts")
        if self.normalized is not None and self.normalized.value < self.observed.value:
            raise ValueError("Normalization precedes observation")
        if self.persisted is not None and (
            self.normalized is None or self.persisted.value < self.normalized.value
        ):
            raise ValueError("Invalid persistence chronology")
        if (self.published is None) != (self.publication_evidence is None):
            raise ValueError("Publication timestamp requires evidence and vice versa")
        if self.publication_evidence is not None and not self.publication_evidence.strip():
            raise ValueError("Empty publication evidence")
        if (
            self.detected_actual
            and self.published is not None
            and (self.published.value > self.observed.value)
        ):
            raise ValueError("Detection precedes publication")
        if self.outcome != "success" and (
            self.detected_actual
            or self.present_fields
            or self.snapshot_match is not None
            or self.normalized is not None
            or self.persisted is not None
        ):
            raise ValueError("Failed opportunity cannot contain successful observations")
        if self.snapshot_match is not None and not self.detected_actual:
            raise ValueError("Snapshot comparison requires an actual value")

    @property
    def detection_ms(self) -> Decimal | None:
        if self.published is None or not self.detected_actual:
            return None
        return elapsed_ms(self.published, self.observed)

    @property
    def processing_ms(self) -> Decimal | None:
        if self.normalized is None:
            return None
        return elapsed_ms(self.observed, self.normalized)

    @property
    def end_to_end_ms(self) -> Decimal | None:
        if self.published is None or self.persisted is None or not self.detected_actual:
            return None
        return elapsed_ms(self.published, self.persisted)


@dataclass(frozen=True)
class Distribution:
    count: int
    p50: Decimal | None
    p90: Decimal | None
    p95: Decimal | None
    p99: Decimal | None


def distribution(values: list[Decimal]) -> Distribution:
    if not values:
        return Distribution(0, None, None, None, None)
    ordered = sorted(values)
    return Distribution(
        len(ordered),
        median(ordered),
        ordered[ceil(len(ordered) * 0.90) - 1],
        ordered[ceil(len(ordered) * 0.95) - 1],
        ordered[ceil(len(ordered) * 0.99) - 1],
    )


def ratio(numerator: int, denominator: int) -> Decimal | None:
    return D(numerator) / D(denominator) if denominator else None


@dataclass(frozen=True)
class ProviderMetrics:
    provider: str
    opportunities: int
    successes: int
    errors: int
    quotas: int
    skipped: int
    availability: Decimal | None
    completeness: Decimal | None
    snapshot_match_rate: Decimal | None
    comparable: int
    detection: Distribution
    http: Distribution
    processing: Distribution
    end_to_end: Distribution


def eligible_samples(
    samples: tuple[LatencySample, ...], mode: Mode, cutoff: DateTimeUTC
) -> tuple[LatencySample, ...]:
    if any(s.mode != mode for s in samples):
        raise ValueError("Mixed telemetry modes")
    seen: dict[str, LatencySample] = {}
    for sample in samples:
        if sample.sample_id in seen and seen[sample.sample_id] != sample:
            raise ValueError("Conflicting sample identity")
        seen[sample.sample_id] = sample
    # A completed sample is unavailable until all its recorded stages are known.
    return tuple(
        s
        for s in seen.values()
        if (s.persisted or s.normalized or s.observed).value <= cutoff.value
    )


def metrics(samples: tuple[LatencySample, ...]) -> ProviderMetrics:
    if not samples or len({(s.provider, s.mode) for s in samples}) != 1:
        raise ValueError("Expected one provider and mode")
    if len({s.sample_id for s in samples}) != len(samples):
        raise ValueError("Duplicate sample identity")
    if len({s.opportunity for s in samples}) != len(samples):
        raise ValueError("Use one terminal sample per provider and opportunity")
    success = [s for s in samples if s.outcome == "success"]
    errors = sum(s.outcome == "error" for s in samples)
    quotas = sum(s.outcome == "quota" for s in samples)
    skipped = sum(s.outcome == "skipped" for s in samples)
    comparable = [s for s in success if s.snapshot_match is not None]
    return ProviderMetrics(
        samples[0].provider,
        len(samples),
        len(success),
        errors,
        quotas,
        skipped,
        ratio(len(success), len(success) + errors + quotas),
        ratio(sum(s.present_fields for s in success), sum(s.expected_fields for s in success)),
        ratio(sum(s.snapshot_match is True for s in comparable), len(comparable)),
        len(comparable),
        distribution([v for s in success if (v := s.detection_ms) is not None]),
        distribution([s.http_ms for s in samples if s.http_ms is not None]),
        distribution([v for s in success if (v := s.processing_ms) is not None]),
        distribution([v for s in success if (v := s.end_to_end_ms) is not None]),
    )


DEFAULT_LATENCY_WEIGHT = Decimal("0.4")
DEFAULT_AVAILABILITY_WEIGHT = Decimal("0.2")
DEFAULT_COMPLETENESS_WEIGHT = Decimal("0.2")
DEFAULT_MATCH_WEIGHT = Decimal("0.2")
DEFAULT_TARGET_MS = Decimal(5000)


@dataclass(frozen=True)
class QualityPolicy:
    latency_weight: Decimal = DEFAULT_LATENCY_WEIGHT
    availability_weight: Decimal = DEFAULT_AVAILABILITY_WEIGHT
    completeness_weight: Decimal = DEFAULT_COMPLETENESS_WEIGHT
    match_weight: Decimal = DEFAULT_MATCH_WEIGHT
    target_ms: Decimal = DEFAULT_TARGET_MS
    min_samples: int = 5

    def __post_init__(self) -> None:
        weights = self.weights
        if any(not w.is_finite() or w < 0 for w in weights) or sum(weights) != 1:
            raise ValueError("Weights must sum to one")
        if not self.target_ms.is_finite() or self.target_ms <= 0 or self.min_samples < 1:
            raise ValueError("Invalid scoring thresholds")

    @property
    def weights(self) -> tuple[Decimal, ...]:
        return (
            self.latency_weight,
            self.availability_weight,
            self.completeness_weight,
            self.match_weight,
        )


def quality_score(m: ProviderMetrics, policy: QualityPolicy) -> Decimal | None:
    if min(m.opportunities - m.skipped, m.detection.count, m.comparable) < policy.min_samples:
        return None
    if m.detection.p95 is None:
        return None
    latency = min(D(1), policy.target_ms / max(D(1), m.detection.p95))
    components = (latency, m.availability, m.completeness, m.snapshot_match_rate)
    total = D(0)
    for weight, component in zip(policy.weights, components, strict=True):
        if component is None:
            return None
        total += weight * component
    return total * 100


def rank_providers(
    samples: tuple[LatencySample, ...],
    mode: Mode,
    cutoff: DateTimeUTC,
    policy: QualityPolicy,
) -> tuple[tuple[ProviderMetrics, Decimal | None], ...]:
    groups: dict[str, list[LatencySample]] = {}
    for sample in eligible_samples(samples, mode, cutoff):
        groups.setdefault(sample.provider, []).append(sample)
    # Rank only identical benchmark opportunity sets. Do not compare unlike workloads.
    cohorts = {frozenset(s.opportunity for s in group) for group in groups.values()}
    results = []
    for group in groups.values():
        m = metrics(tuple(group))
        results.append((m, quality_score(m, policy) if len(cohorts) == 1 else None))
    return tuple(sorted(results, key=lambda r: (r[1] is None, -(r[1] or D(0)), r[0].provider)))


def polling_interval(requested_seconds: int, provider_minimum: int, retry_after: int = 0) -> int:
    if requested_seconds <= 0 or provider_minimum <= 0 or retry_after < 0:
        raise ValueError("Invalid polling interval")
    return max(requested_seconds, provider_minimum, retry_after)
