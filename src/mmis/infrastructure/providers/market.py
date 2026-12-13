"""Explicit market mappings; daily closes and tick mids remain distinct."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode

from mmis.domain.entities import MarketQuote
from mmis.domain.value_objects import AssetSymbol, DateTimeUTC
from mmis.infrastructure.catalogs.loader import Catalog
from mmis.infrastructure.providers.http import HttpClient


@dataclass(frozen=True)
class QuoteMapping:
    provider: str
    external: str
    symbol: str
    currency: str
    venue: str
    kind: str
    mode: str


@dataclass(frozen=True)
class QuoteObservation:
    quote: MarketQuote
    mapping: QuoteMapping

    def __post_init__(self) -> None:
        if (
            self.quote.asset.value != self.mapping.symbol
            or self.quote.provider_id != self.mapping.provider
        ):
            raise ValueError("Mapping differs from quote")
        if self.mapping.mode not in {"fixture", "live"}:
            raise ValueError("Invalid mode")
        if self.mapping.kind not in {"daily_close", "tick_mid"}:
            raise ValueError("Invalid price kind")
        if self.quote.price <= 0:
            raise ValueError("Positive prices required in phase 17")


def load_mappings(path: Path, catalog: Catalog, mode: str) -> tuple[QuoteMapping, ...]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if mode not in {"fixture", "live"} or not isinstance(rows, list):
        raise ValueError("Invalid mapping document")
    assets = {a.symbol.value: a.currency.value for a in catalog.assets}
    result: list[QuoteMapping] = []
    keys: set[tuple[str, str]] = set()
    for row in rows:
        if row.get("approved") is not True:
            raise ValueError("Mapping not approved")
        m = QuoteMapping(
            **{
                k: row[k]
                for k in ("provider", "external", "symbol", "currency", "venue", "kind", "mode")
            }
        )
        expected = {"mt5_market": "tick_mid", "twelve_data": "daily_close"}
        if (
            m.mode != mode
            or expected.get(m.provider) != m.kind
            or assets.get(m.symbol) != m.currency
            or not m.external.strip()
            or not m.venue.strip()
        ):
            raise ValueError("Invalid mapping")
        key = (m.provider, m.external)
        if key in keys:
            raise ValueError("Duplicate mapping")
        keys.add(key)
        result.append(m)
    return tuple(result)


def number(raw: object) -> Decimal:
    if not isinstance(raw, (str, int, Decimal)) or isinstance(raw, bool):
        raise TypeError("Invalid numeric field")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError("Invalid price") from None
    if not value.is_finite() or not 0 < value <= Decimal(10**12):
        raise ValueError("Price outside supported range")
    return value


def normalize_quote(
    payload: bytes, mapping: QuoteMapping, observed: DateTimeUTC
) -> QuoteObservation:
    if len(payload) > 2_000_000:
        raise ValueError("Payload too large")
    row = json.loads(payload, parse_float=Decimal)
    if not isinstance(row, dict) or row.get("status") == "error":
        raise ValueError("Invalid provider response")
    if row.get("symbol") != mapping.external or row.get("currency") != mapping.currency:
        raise ValueError("Symbol or currency mismatch")
    if mapping.provider == "twelve_data" and mapping.kind == "daily_close":
        if row.get("exchange") != mapping.venue:
            raise ValueError("Exchange mismatch")
        # API timestamp may describe a bar rather than a trade. Do not use for event reactions.
        price = number(row["close"])
        timestamp = row["timestamp"]
        if type(timestamp) is not int:
            raise ValueError("Integer timestamp required")
        quoted = datetime.fromtimestamp(timestamp, UTC)
    elif mapping.provider == "mt5_market" and mapping.kind == "tick_mid":
        if row.get("venue") != mapping.venue or row.get("mode") != mapping.mode:
            raise ValueError("MT5 provenance mismatch")
        bid, ask = number(row["bid"]), number(row["ask"])
        if ask < bid:
            raise ValueError("Crossed spread")
        price = (bid + ask) / 2
        # Local bridge contract requires an explicitly verified UTC timestamp.
        quoted = datetime.fromisoformat(row["quoted_at"])
        if quoted.utcoffset() is None or quoted.utcoffset() != timedelta(0):
            raise ValueError("Verified UTC timestamp required")
    else:
        raise ValueError("Unsupported provider or price kind")
    return QuoteObservation(
        MarketQuote(
            AssetSymbol(mapping.symbol), mapping.provider, price, DateTimeUTC(quoted), observed
        ),
        mapping,
    )


def fetch_twelve(
    http: HttpClient, mapping: QuoteMapping, key: str, *, authorized: bool = False
) -> bytes:
    if not authorized or mapping.mode != "live" or mapping.provider != "twelve_data":
        raise ValueError("Explicit live authorization required")
    if not key.strip():
        raise ValueError("Twelve Data key required")
    query = urlencode(
        {"symbol": mapping.external, "exchange": mapping.venue, "interval": "1day", "apikey": key}
    )
    return http.get("https://api.twelvedata.com/quote?" + query)
