"""Immutable records. A revision creates a new release, never overwrites one."""

from dataclasses import dataclass
from decimal import Decimal

from mmis.domain.enums import (
    AlertStatus,
    AlertType,
    AssetClass,
    EventStatus,
    ForecastKind,
    Frequency,
    ImpactDirection,
    Importance,
    IndicatorCategory,
    NewsCategory,
    ProviderType,
    SurpriseDirection,
    Unit,
)
from mmis.domain.value_objects import (
    AssetSymbol,
    ConfidenceScore,
    CountryCode,
    CurrencyCode,
    DateTimeUTC,
    EconomicValue,
    IndicatorCode,
    Latency,
    RelevanceScore,
    finite,
    require_text,
)


@dataclass(frozen=True, slots=True)
class EconomicIndicator:
    code: IndicatorCode
    name_es: str
    country: CountryCode
    currency: CurrencyCode
    category: IndicatorCategory
    frequency: Frequency
    unit: Unit
    importance: Importance

    def __post_init__(self) -> None:
        require_text(self.name_es)


@dataclass(frozen=True, slots=True)
class EconomicEvent:
    id: str
    indicator: IndicatorCode
    scheduled_at: DateTimeUTC
    reference_period: str
    status: EventStatus = EventStatus.SCHEDULED

    def __post_init__(self) -> None:
        require_text(self.id)
        require_text(self.reference_period)


@dataclass(frozen=True, slots=True)
class EconomicRelease:
    id: str
    event_id: str
    provider_id: str
    observed_at: DateTimeUTC
    actual: EconomicValue | None = None
    previous: EconomicValue | None = None
    previous_revised: EconomicValue | None = None
    published_at: DateTimeUTC | None = None
    revision: int = 0
    supersedes_id: str | None = None
    qualitative_text: str | None = None

    def __post_init__(self) -> None:
        for text in (self.id, self.event_id, self.provider_id):
            require_text(text)
        if self.actual is None and not (self.qualitative_text or "").strip():
            raise ValueError("Release requires numeric or qualitative data")
        if self.revision < 0 or bool(self.revision) != bool(self.supersedes_id):
            raise ValueError("Invalid revision chain")
        if self.supersedes_id == self.id:
            raise ValueError("Self revision")
        if self.published_at and self.published_at.value > self.observed_at.value:
            raise ValueError("Publication after observation")
        if len({v.unit for v in (self.actual, self.previous, self.previous_revised) if v}) > 1:
            raise ValueError("Release unit mismatch")


@dataclass(frozen=True, slots=True)
class ConsensusForecast:
    id: str
    event_id: str
    provider_id: str
    value: EconomicValue
    observed_at: DateTimeUTC
    kind: ForecastKind = ForecastKind.CONSENSUS

    def __post_init__(self) -> None:
        for text in (self.id, self.event_id, self.provider_id):
            require_text(text)


@dataclass(frozen=True, slots=True)
class FinancialAsset:
    symbol: AssetSymbol
    name: str
    asset_class: AssetClass
    currency: CurrencyCode

    def __post_init__(self) -> None:
        require_text(self.name)


@dataclass(frozen=True, slots=True)
class EconomicSurprise:
    event_id: str
    release_id: str
    forecast_id: str | None
    difference: EconomicValue | None
    direction: SurpriseDirection

    def __post_init__(self) -> None:
        if self.difference is None:
            if self.direction != SurpriseDirection.UNKNOWN:
                raise ValueError("Missing surprise value")
        else:
            value = self.difference.value
            expected = (
                SurpriseDirection.ABOVE
                if value > 0
                else (SurpriseDirection.BELOW if value < 0 else SurpriseDirection.IN_LINE)
            )
            if self.direction != expected or not self.forecast_id:
                raise ValueError("Inconsistent surprise")


@dataclass(frozen=True, slots=True)
class ImpactAssessment:
    event_id: str
    asset: AssetSymbol
    direction: ImpactDirection
    explanation_es: str
    rule_version: str
    assessed_at: DateTimeUTC
    confidence: ConfidenceScore | None = None

    def __post_init__(self) -> None:
        require_text(self.explanation_es)
        require_text(self.rule_version)


@dataclass(frozen=True, slots=True)
class NewsArticle:
    id: str
    provider_id: str
    title: str
    url: str
    published_at: DateTimeUTC
    observed_at: DateTimeUTC
    category: NewsCategory = NewsCategory.OTHER
    summary: str = ""

    def __post_init__(self) -> None:
        for text in (self.id, self.provider_id, self.title):
            require_text(text)
        if not self.url.startswith(("https://", "http://")):
            raise ValueError("HTTP(S) news URL required")
        if self.published_at.value > self.observed_at.value:
            raise ValueError("Publication after observation")


@dataclass(frozen=True, slots=True)
class NewsAssetImpact:
    article_id: str
    asset: AssetSymbol
    direction: ImpactDirection
    relevance: RelevanceScore
    explanation_es: str


@dataclass(frozen=True, slots=True)
class MarketQuote:
    asset: AssetSymbol
    provider_id: str
    price: Decimal
    quoted_at: DateTimeUTC
    observed_at: DateTimeUTC

    def __post_init__(self) -> None:
        finite(self.price)
        require_text(self.provider_id)
        if self.quoted_at.value > self.observed_at.value:
            raise ValueError("Quote after observation")
        # Negative prices and yields are possible; do not reject them globally.


@dataclass(frozen=True, slots=True)
class Provider:
    id: str
    name: str
    kind: ProviderType
    enabled: bool = True

    def __post_init__(self) -> None:
        require_text(self.id)
        require_text(self.name)


@dataclass(frozen=True, slots=True)
class ProviderObservation:
    id: str
    provider_id: str
    observed_at: DateTimeUTC
    http_latency: Latency | None = None
    event_id: str | None = None
    success: bool = True


@dataclass(frozen=True, slots=True)
class Alert:
    id: str
    dedup_key: str
    kind: AlertType
    recipient: str
    message_es: str
    created_at: DateTimeUTC
    status: AlertStatus = AlertStatus.PENDING
    relevance: RelevanceScore | None = None

    def __post_init__(self) -> None:
        for text in (self.id, self.dedup_key, self.recipient, self.message_es):
            require_text(text)


@dataclass(frozen=True, slots=True)
class AlertSubscription:
    id: str
    recipient: str
    minimum_relevance: RelevanceScore
    assets: tuple[AssetSymbol, ...] = ()
    enabled: bool = True

    def __post_init__(self) -> None:
        require_text(self.id)
        require_text(self.recipient)
        if not isinstance(self.assets, tuple):
            raise TypeError("Assets must be immutable tuple")
