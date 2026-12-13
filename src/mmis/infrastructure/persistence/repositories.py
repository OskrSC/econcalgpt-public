"""SQLAlchemy repositories: exact replay is idempotent, conflicts are rejected."""

import hashlib
from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import Table, insert, select
from sqlalchemy.orm import Session

from mmis.application.domain_dto import to_json
from mmis.domain.entities import ConsensusForecast, EconomicRelease, MarketQuote
from mmis.domain.enums import ForecastKind
from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.persistence.codec import decode

T = TypeVar("T")


def stamp(value: DateTimeUTC) -> str:
    return value.value.isoformat(timespec="microseconds")


def quote_key(quote: MarketQuote) -> str:
    key = "|".join(
        (quote.asset.value, quote.provider_id, stamp(quote.quoted_at), stamp(quote.observed_at))
    )
    return hashlib.sha256(key.encode()).hexdigest()


class ConflictError(ValueError):
    pass


class SqlRepository[T]:
    def __init__(
        self,
        session: Session,
        table: Table,
        kind: type[T],
        key: Callable[[T], str],
        indexes: Callable[[T], dict[str, Any]],
    ) -> None:
        self.session = session
        self.table = table
        self.kind = kind
        self.key = key
        self.indexes = indexes

    def get(self, key: str) -> T | None:
        payload = self.session.execute(
            select(self.table.c.payload).where(self.table.c.id == key)
        ).scalar_one_or_none()
        return None if payload is None else decode(self.kind, payload)

    def add(self, entity: T) -> None:
        key = self.key(entity)
        existing = self.get(key)
        if existing is not None:
            if existing != entity:
                raise ConflictError(f"Immutable record conflict: {key}")
            return
        self.session.execute(
            insert(self.table).values(id=key, payload=to_json(entity), **self.indexes(entity))
        )

    def all(self) -> tuple[T, ...]:
        rows = self.session.execute(
            select(self.table.c.payload).order_by(self.table.c.id)
        ).scalars()
        return tuple(decode(self.kind, row) for row in rows)


class ReleaseRepository(SqlRepository[EconomicRelease]):
    def add(self, entity: EconomicRelease) -> None:
        if entity.supersedes_id:
            previous = self.get(entity.supersedes_id)
            if (
                previous is None
                or previous.event_id != entity.event_id
                or previous.provider_id != entity.provider_id
                or previous.revision + 1 != entity.revision
                or previous.observed_at.value > entity.observed_at.value
            ):
                raise ConflictError("Invalid revision chain")
        super().add(entity)

    def history(self, event_id: str) -> tuple[EconomicRelease, ...]:
        rows = self.session.execute(
            select(self.table.c.payload)
            .where(self.table.c.event_id == event_id)
            .order_by(self.table.c.observed_at, self.table.c.revision, self.table.c.id)
        ).scalars()
        return tuple(decode(EconomicRelease, row) for row in rows)


class ForecastRepository(SqlRepository[ConsensusForecast]):
    def before(
        self, event_id: str, cutoff: DateTimeUTC, provider_id: str
    ) -> ConsensusForecast | None:
        query = (
            select(self.table.c.payload)
            .where(
                self.table.c.event_id == event_id,
                self.table.c.observed_at < stamp(cutoff),
                self.table.c.provider_id == provider_id,
                self.table.c.kind == ForecastKind.CONSENSUS.value,
            )
            .order_by(self.table.c.observed_at.desc(), self.table.c.id.desc())
            .limit(1)
        )
        row = self.session.execute(query).scalar_one_or_none()
        return None if row is None else decode(ConsensusForecast, row)
