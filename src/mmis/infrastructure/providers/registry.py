"""Explicit opt-in, ordered calendar adapters; no implicit live activation."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.providers.resilience import TemporaryProviderError


@dataclass(frozen=True)
class ProviderCapabilities:
    calendar: bool = True
    forecasts: bool = True
    releases: bool = True


class BaseProvider(Protocol):
    id: str
    capabilities: ProviderCapabilities

    def fetch(self, start: DateTimeUTC, end: DateTimeUTC) -> bytes: ...


class ProviderRegistry:
    def __init__(self) -> None:
        self.providers: dict[str, BaseProvider] = {}

    def register(self, provider: BaseProvider) -> None:
        if not provider.id or provider.id in self.providers:
            raise ValueError("Duplicate or empty provider ID")
        self.providers[provider.id] = provider

    def candidates(self, ids: tuple[str, ...]) -> tuple[BaseProvider, ...]:
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("Invalid provider order")
        result = tuple(self.providers[key] for key in ids)
        if any(
            not (p.capabilities.calendar and p.capabilities.forecasts and p.capabilities.releases)
            for p in result
        ):
            raise ValueError("Incomplete calendar capability")
        return result


class ProviderFactory:
    def __init__(self, builders: dict[str, Callable[[], BaseProvider]]) -> None:
        self.builders = dict(builders)

    def create(self, key: str) -> BaseProvider:
        provider = self.builders[key]()
        if provider.id != key:
            raise ValueError("Provider factory ID mismatch")
        return provider


class FallbackStrategy:
    def fetch(
        self, candidates: tuple[BaseProvider, ...], start: DateTimeUTC, end: DateTimeUTC
    ) -> tuple[str, bytes]:
        if start.value >= end.value:
            raise ValueError("Invalid acquisition interval")
        for provider in candidates:
            try:
                return provider.id, provider.fetch(start, end)
            except TemporaryProviderError:
                continue
        raise TemporaryProviderError("No eligible provider returned data")
