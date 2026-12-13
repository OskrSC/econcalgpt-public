"""Point-in-time economic surprises; numerical direction is not asset impact."""

from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from statistics import median

from mmis.domain.entities import ConsensusForecast, EconomicEvent, EconomicRelease
from mmis.domain.enums import ForecastKind, SurpriseDirection
from mmis.domain.services import classify_surprise
from mmis.domain.value_objects import DateTimeUTC, EconomicValue

D = Decimal


@dataclass(frozen=True)
class SurprisePolicy:
    providers: tuple[str, ...]
    min_history: int = 20
    max_history: int = 60
    relative_floor: Decimal = field(default_factory=lambda: D("0"))

    def __post_init__(self) -> None:
        if not self.providers or len(set(self.providers)) != len(self.providers):
            raise ValueError("Provide unique consensus providers in priority order")
        if any(not p.strip() for p in self.providers):
            raise ValueError("Empty provider identity")
        if not 2 <= self.min_history <= self.max_history:
            raise ValueError("Invalid history limits")
        if not self.relative_floor.is_finite() or self.relative_floor < 0:
            raise ValueError("Invalid relative floor")


@dataclass(frozen=True)
class Evidence:
    event: EconomicEvent
    release: EconomicRelease
    forecasts: tuple[ConsensusForecast, ...]
    mode: str = "fixture"

    def __post_init__(self) -> None:
        if self.mode not in ("fixture", "live"):
            raise ValueError("Invalid mode")
        if self.release.event_id != self.event.id or any(
            f.event_id != self.event.id for f in self.forecasts
        ):
            raise ValueError("Event identity mismatch")
        seen: dict[str, ConsensusForecast] = {}
        for forecast in self.forecasts:
            if forecast.id in seen and seen[forecast.id] != forecast:
                raise ValueError("Conflicting forecast identity")
            seen[forecast.id] = forecast


@dataclass(frozen=True)
class SurpriseReport:
    event_id: str
    code: str
    release_id: str
    mode: str
    cutoff: DateTimeUTC
    policy: SurprisePolicy
    release: EconomicRelease
    status: str
    direction: SurpriseDirection
    forecast: ConsensusForecast | None = None
    difference: EconomicValue | None = None
    relative_percent: Decimal | None = None
    history_ids: tuple[str, ...] = ()
    mean: Decimal | None = None
    sample_sd: Decimal | None = None
    z_score: Decimal | None = None
    robust_z: Decimal | None = None
    magnitude: str = "unknown"


def select_consensus(evidence: Evidence, policy: SurprisePolicy) -> ConsensusForecast | None:
    release = evidence.release
    if release.published_at is None or release.actual is None:
        return None
    for provider in policy.providers:
        candidates = [
            f
            for f in evidence.forecasts
            if f.provider_id == provider
            and f.kind == ForecastKind.CONSENSUS
            and f.observed_at.value < release.published_at.value
            and f.value.unit == release.actual.unit
        ]
        if not candidates:
            continue
        latest = max(f.observed_at.value for f in candidates)
        tied = [f for f in candidates if f.observed_at.value == latest]
        if len({f.value for f in tied}) != 1:
            raise ValueError("Conflicting consensus at same observation time")
        return min(tied, key=lambda f: f.id)
    return None


def magnitude(z: Decimal | None) -> str:
    if z is None:
        return "unknown"
    absolute = abs(z)
    if absolute < 1:
        return "low"
    if absolute < 2:
        return "moderate"
    if absolute < 3:
        return "high"
    return "extreme"


def analyze(
    evidence: Evidence,
    historical: tuple[Evidence, ...],
    cutoff: DateTimeUTC,
    policy: SurprisePolicy,
) -> SurpriseReport:
    release = evidence.release
    base = (
        evidence.event.id,
        evidence.event.indicator.value,
        release.id,
        evidence.mode,
        cutoff,
        policy,
        release,
    )
    if any(item.mode != evidence.mode for item in historical):
        raise ValueError("Cannot mix fixture and live evidence")
    reason = None
    if release.observed_at.value > cutoff.value:
        reason = "not_observed"
    elif release.revision:
        reason = "revision"
    elif release.actual is None:
        reason = "qualitative"
    elif release.published_at is None:
        reason = "publication_unknown"
    if reason is not None:
        return SurpriseReport(*base, reason, SurpriseDirection.UNKNOWN)
    forecast = select_consensus(evidence, policy)
    if forecast is None:
        return SurpriseReport(*base, "consensus_unknown", SurpriseDirection.UNKNOWN)
    publication = release.published_at
    if publication is None:
        raise ValueError("Publication required")
    actual = release.actual
    if actual is None:
        raise ValueError("Actual required")
    with localcontext() as ctx:
        ctx.prec = 50
        surprise = classify_surprise(release, forecast)
        diff = surprise.difference
        if diff is None:
            raise ValueError("Unexpected missing difference")
        relative = None
        if abs(forecast.value.value) > policy.relative_floor:
            relative = diff.value / abs(forecast.value.value) * 100
        # Same indicator, actual provider, consensus provider and unit; no current event.
        # Require the entire historical release to have been observed before publication.
        unique: dict[str, Evidence] = {}
        for item in historical:
            old = item.release
            if (
                item.event.id == evidence.event.id
                or item.event.indicator != evidence.event.indicator
                or old.provider_id != release.provider_id
                or old.revision != 0
                or old.actual is None
                or old.actual.unit != actual.unit
                or old.published_at is None
                or old.observed_at.value >= publication.value
            ):
                continue
            if item.event.id in unique and unique[item.event.id] != item:
                raise ValueError("Ambiguous historical event")
            unique[item.event.id] = item
        eligible: list[tuple[Evidence, Decimal]] = []
        for item in unique.values():
            past_forecast = select_consensus(item, policy)
            if past_forecast is None or past_forecast.provider_id != forecast.provider_id:
                continue
            past_diff = classify_surprise(item.release, past_forecast).difference
            if past_diff is not None:
                eligible.append((item, past_diff.value))
        eligible.sort(key=lambda pair: (pair[0].release.observed_at.value, pair[0].event.id))
        eligible = eligible[-policy.max_history :]
        ids = tuple(item.event.id for item, _ in eligible)
        values = [value for _, value in eligible]
        mean = sd = z = robust = None
        if len(values) >= policy.min_history:
            mean = sum(values, D(0)) / len(values)
            sd = (sum(((v - mean) ** 2 for v in values), D(0)) / (len(values) - 1)).sqrt()
            if sd:
                z = (diff.value - mean) / sd
            center = median(values)
            mad = median([abs(v - center) for v in values])
            if mad:
                robust = D("0.67448975") * (diff.value - center) / mad
        return SurpriseReport(
            *base,
            "calculated",
            surprise.direction,
            forecast,
            diff,
            relative,
            ids,
            mean,
            sd,
            z,
            robust,
            magnitude(z),
        )


def revision_difference(
    original: EconomicRelease,
    revision: EconomicRelease,
    cutoff: DateTimeUTC,
) -> EconomicValue | None:
    """Adjacent revision delta, never a new surprise against market consensus."""
    if (
        original.event_id != revision.event_id
        or original.provider_id != revision.provider_id
        or revision.supersedes_id != original.id
        or revision.revision != original.revision + 1
        or revision.observed_at.value < original.observed_at.value
    ):
        raise ValueError("Invalid adjacent revision")
    if (
        revision.observed_at.value > cutoff.value
        or original.actual is None
        or revision.actual is None
    ):
        return None
    return revision.actual.difference(original.actual)
