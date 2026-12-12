"""Immutable values; no implicit rounding or vendor scaling."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from mmis.domain.enums import Unit


def require_text(value: str) -> None:
    if not value.strip():
        raise ValueError("Empty identifier or text")


def finite(value: Decimal) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("Expected finite Decimal")


@dataclass(frozen=True, slots=True)
class IndicatorCode:
    value: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,79}", self.value):
            raise ValueError("Invalid indicator code")


@dataclass(frozen=True, slots=True)
class AssetSymbol:
    value: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9./_=-]{0,39}", self.value):
            raise ValueError("Invalid asset symbol")


@dataclass(frozen=True, slots=True)
class CountryCode:
    value: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z]{2}", self.value):
            raise ValueError("Expected alpha-2 country code")


@dataclass(frozen=True, slots=True)
class CurrencyCode:
    value: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z]{3}", self.value):
            raise ValueError("Expected alpha-3 currency code")


@dataclass(frozen=True, slots=True)
class DateTimeUTC:
    value: datetime

    def __post_init__(self) -> None:
        if self.value.utcoffset() is None:
            raise ValueError("Timezone required")
        object.__setattr__(self, "value", self.value.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class EconomicValue:
    value: Decimal
    unit: Unit

    def __post_init__(self) -> None:
        finite(self.value)
        if not isinstance(self.unit, Unit) or self.unit is Unit.QUALITATIVE:
            raise ValueError("Numeric unit required")

    def difference(self, other: "EconomicValue") -> "EconomicValue":
        if self.unit != other.unit:
            raise ValueError("Unit mismatch")
        unit = Unit.PERCENTAGE_POINT if self.unit == Unit.PERCENT else self.unit
        return EconomicValue(self.value - other.value, unit)


@dataclass(frozen=True, slots=True)
class Percentage:
    value: Decimal

    def __post_init__(self) -> None:
        finite(self.value)


@dataclass(frozen=True, slots=True)
class Latency:
    milliseconds: Decimal

    def __post_init__(self) -> None:
        finite(self.milliseconds)
        if self.milliseconds < 0:
            raise ValueError("Negative duration")


@dataclass(frozen=True, slots=True)
class RelevanceScore:
    value: Decimal

    def __post_init__(self) -> None:
        finite(self.value)
        if not 0 <= self.value <= 100:
            raise ValueError("Relevance outside 0..100")


@dataclass(frozen=True, slots=True)
class ConfidenceScore:
    value: Decimal

    def __post_init__(self) -> None:
        finite(self.value)
        if not 0 <= self.value <= 1:
            raise ValueError("Confidence outside 0..1")
