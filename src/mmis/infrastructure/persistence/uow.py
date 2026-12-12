"""Explicit commit; rollback by default; one transaction per context."""

from types import TracebackType
from typing import Self

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from mmis.domain.entities import (
    Alert,
    ConsensusForecast,
    EconomicEvent,
    EconomicIndicator,
    EconomicRelease,
    FinancialAsset,
    MarketQuote,
    NewsArticle,
    Provider,
    ProviderObservation,
)
from mmis.infrastructure.persistence import schema as s
from mmis.infrastructure.persistence.repositories import (
    ForecastRepository,
    ReleaseRepository,
    SqlRepository,
    quote_key,
    stamp,
)


class SqlUnitOfWork:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.active = False
        self.completed = False

    def __enter__(self) -> Self:
        if self.active:
            raise RuntimeError("Unit of work already active")
        self.session = Session(self.engine, autobegin=False)
        self.session.begin()
        self.active = True
        self.completed = False
        db = self.session
        self.indicators = SqlRepository(
            db, s.indicators, EconomicIndicator, lambda x: x.code.value, lambda x: {}
        )
        self.assets = SqlRepository(
            db, s.assets, FinancialAsset, lambda x: x.symbol.value, lambda x: {}
        )
        self.providers = SqlRepository(db, s.providers, Provider, lambda x: x.id, lambda x: {})
        self.events = SqlRepository(
            db,
            s.events,
            EconomicEvent,
            lambda x: x.id,
            lambda x: {"indicator_code": x.indicator.value, "scheduled_at": stamp(x.scheduled_at)},
        )
        self.releases = ReleaseRepository(
            db,
            s.releases,
            EconomicRelease,
            lambda x: x.id,
            lambda x: {
                "event_id": x.event_id,
                "provider_id": x.provider_id,
                "observed_at": stamp(x.observed_at),
                "revision": x.revision,
                "supersedes_id": x.supersedes_id,
            },
        )
        self.forecasts = ForecastRepository(
            db,
            s.forecasts,
            ConsensusForecast,
            lambda x: x.id,
            lambda x: {
                "event_id": x.event_id,
                "provider_id": x.provider_id,
                "observed_at": stamp(x.observed_at),
                "kind": x.kind.value,
            },
        )
        self.news = SqlRepository(
            db, s.news, NewsArticle, lambda x: x.id, lambda x: {"provider_id": x.provider_id}
        )
        self.quotes = SqlRepository(
            db,
            s.quotes,
            MarketQuote,
            quote_key,
            lambda x: {
                "asset": x.asset.value,
                "provider_id": x.provider_id,
                "quoted_at": stamp(x.quoted_at),
                "observed_at": stamp(x.observed_at),
            },
        )
        self.alerts = SqlRepository(
            db,
            s.alerts,
            Alert,
            lambda x: x.id,
            lambda x: {"dedup_key": x.dedup_key, "status": x.status.value},
        )
        self.observations = SqlRepository(
            db,
            s.observations,
            ProviderObservation,
            lambda x: x.id,
            lambda x: {"provider_id": x.provider_id, "event_id": x.event_id},
        )
        return self

    def commit(self) -> None:
        if not self.active or self.completed:
            raise RuntimeError("No active transaction")
        self.session.commit()
        self.completed = True

    def rollback(self) -> None:
        if not self.active or self.completed:
            raise RuntimeError("No active transaction")
        self.session.rollback()
        self.completed = True

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if not self.completed:
                self.session.rollback()
        finally:
            self.session.close()
            self.active = False
