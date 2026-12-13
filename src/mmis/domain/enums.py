"""Stable domain vocabulary, independent of data vendors."""

from enum import StrEnum


class Importance(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EventStatus(StrEnum):
    SCHEDULED = "scheduled"
    PENDING = "pending"
    PUBLISHED = "published"
    REVISED = "revised"
    DELAYED = "delayed"
    CANCELLED = "cancelled"
    CONFLICTING = "conflicting"


class SurpriseDirection(StrEnum):
    ABOVE = "above"
    BELOW = "below"
    IN_LINE = "in_line"
    UNKNOWN = "unknown"


class AssetClass(StrEnum):
    EQUITY = "equity"
    INDEX = "index"
    ETF = "etf"
    FOREX = "forex"
    METAL = "metal"
    ENERGY = "energy"
    BOND = "bond"
    YIELD = "yield"
    VOLATILITY = "volatility"


class ImpactDirection(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    CONTEXTUAL = "contextual"
    UNKNOWN = "unknown"


class IndicatorCategory(StrEnum):
    INFLATION = "inflation"
    EMPLOYMENT = "employment"
    GROWTH = "growth"
    MONETARY = "monetary"
    ENERGY = "energy"
    HOUSING = "housing"
    CONSUMPTION = "consumption"
    TRADE = "trade"
    OTHER = "other"


class Frequency(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    IRREGULAR = "irregular"


class ProviderType(StrEnum):
    CALENDAR = "calendar"
    OFFICIAL = "official"
    NEWS = "news"
    MARKET = "market"
    NOTIFICATION = "notification"


class NewsCategory(StrEnum):
    MONETARY = "monetary"
    GEOPOLITICAL = "geopolitical"
    CORPORATE = "corporate"
    MACRO = "macro"
    ENERGY = "energy"
    OTHER = "other"


class AlertType(StrEnum):
    RELEASE = "release"
    REMINDER = "reminder"
    NEWS = "news"
    REVISION = "revision"
    SYSTEM = "system"


class AlertStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class Unit(StrEnum):
    PERCENT = "percent"
    PERCENTAGE_POINT = "percentage_point"
    BASIS_POINT = "basis_point"
    COUNT = "count"
    INDEX_POINT = "index_point"
    BARREL = "barrel"
    USD = "usd"
    QUALITATIVE = "qualitative"


class ForecastKind(StrEnum):
    CONSENSUS = "consensus"
    PROVIDER_ESTIMATE = "provider_estimate"
    MODEL = "model"
