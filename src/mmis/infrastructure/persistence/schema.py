"""Relational indexes and lossless immutable payloads."""

from sqlalchemy import (
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)

metadata = MetaData()


def table(name: str, *columns: Column, constraints: tuple = ()) -> Table:
    return Table(
        name,
        metadata,
        Column("id", String(128), primary_key=True),
        Column("payload", Text, nullable=False),
        *columns,
        *constraints,
    )


indicators = table("indicators")
assets = table("assets")
providers = table("providers")
events = table(
    "economic_events",
    Column("indicator_code", ForeignKey("indicators.id"), nullable=False),
    Column("scheduled_at", String(40), nullable=False),
)
releases = table(
    "event_releases",
    Column("event_id", ForeignKey("economic_events.id"), nullable=False),
    Column("provider_id", ForeignKey("providers.id"), nullable=False),
    Column("observed_at", String(40), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("supersedes_id", ForeignKey("event_releases.id")),
    constraints=(UniqueConstraint("event_id", "provider_id", "revision"),),
)
forecasts = table(
    "event_forecasts",
    Column("event_id", ForeignKey("economic_events.id"), nullable=False),
    Column("provider_id", ForeignKey("providers.id"), nullable=False),
    Column("observed_at", String(40), nullable=False),
    Column("kind", String(32), nullable=False),
)
news = table("news_articles", Column("provider_id", ForeignKey("providers.id"), nullable=False))
quotes = table(
    "market_quotes",
    Column("asset", ForeignKey("assets.id"), nullable=False),
    Column("provider_id", ForeignKey("providers.id"), nullable=False),
    Column("quoted_at", String(40), nullable=False),
    Column("observed_at", String(40), nullable=False),
)
alerts = table(
    "alert_outbox",
    Column("dedup_key", String(256), nullable=False, unique=True),
    Column("status", String(32), nullable=False),
)
observations = table(
    "provider_observations",
    Column("provider_id", ForeignKey("providers.id"), nullable=False),
    Column("event_id", ForeignKey("economic_events.id"), nullable=True),
)
Index("ix_events_scheduled", events.c.scheduled_at)
Index("ix_forecasts_event_time", forecasts.c.event_id, forecasts.c.observed_at)
Index("ix_releases_event_time", releases.c.event_id, releases.c.observed_at)
Index("ix_quotes_asset_time", quotes.c.asset, quotes.c.quoted_at)
