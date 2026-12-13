"""Load and validate a complete catalog before any database operation."""

import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mmis.domain.entities import EconomicIndicator, FinancialAsset, Provider
from mmis.domain.enums import (
    AssetClass,
    Frequency,
    Importance,
    IndicatorCategory,
    ProviderType,
    Unit,
)
from mmis.domain.value_objects import AssetSymbol, CountryCode, CurrencyCode, IndicatorCode


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def read(root: Path, name: str) -> list[Any]:
    data = json.loads((root / f"{name}.json").read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError(f"{name}: expected array")
    return data


def unique(values: list[str], label: str) -> set[str]:
    result = set(values)
    if len(result) != len(values) or any(not v.strip() for v in values):
        raise ValueError(f"{label}: duplicate or empty key")
    return result


@dataclass(frozen=True)
class Catalog:
    indicators: tuple[EconomicIndicator, ...]
    assets: tuple[FinancialAsset, ...]
    providers: tuple[Provider, ...]
    countries: tuple[str, ...]
    currencies: tuple[str, ...]
    indicator_aliases: dict[tuple[str, str, str], str]
    asset_symbols: dict[tuple[str, str], str]

    def indicator_code(self, provider: str, country: str, alias: str) -> str | None:
        return self.indicator_aliases.get((provider, country, normalize(alias)))

    def asset_symbol(self, provider: str, alias: str) -> str | None:
        return self.asset_symbols.get((provider, normalize(alias)))


def load_catalog(root: Path) -> Catalog:
    currencies = unique([CurrencyCode(x).value for x in read(root, "currencies")], "currencies")
    country_rows = read(root, "countries")
    countries = unique([CountryCode(x["code"]).value for x in country_rows], "countries")
    country_currency = {x["code"]: x["currency"] for x in country_rows}
    if not set(country_currency.values()) <= currencies:
        raise ValueError("Unknown country currency")
    units = unique([Unit(x).value for x in read(root, "units")], "units")
    if units != {u.value for u in Unit}:
        raise ValueError("Unit catalog differs from domain")
    indicators = tuple(
        EconomicIndicator(
            IndicatorCode(x["code"]),
            x["name_es"],
            CountryCode(x["country"]),
            CurrencyCode(x["currency"]),
            IndicatorCategory(x["category"]),
            Frequency(x["frequency"]),
            Unit(x["unit"]),
            Importance(x["importance"]),
        )
        for x in read(root, "indicators_us") + read(root, "indicators_global")
    )
    assets = tuple(
        FinancialAsset(
            AssetSymbol(x["symbol"]),
            x["name"],
            AssetClass(x["asset_class"]),
            CurrencyCode(x["currency"]),
        )
        for x in read(root, "assets")
    )
    providers = tuple(
        Provider(x["id"], x["name"], ProviderType(x["kind"]), x["enabled"])
        for x in read(root, "providers")
    )
    indicator_ids = unique([x.code.value for x in indicators], "indicators")
    asset_ids = unique([x.symbol.value for x in assets], "assets")
    provider_ids = unique([x.id for x in providers], "providers")
    by_indicator = {x.code.value: x for x in indicators}
    for i in indicators:
        if country_currency.get(i.country.value) != i.currency.value:
            raise ValueError(f"Invalid indicator country/currency: {i.code.value}")
    if any(a.currency.value not in currencies for a in assets):
        raise ValueError("Unknown asset currency")
    if any(type(p.enabled) is not bool for p in providers):
        raise ValueError("Provider enabled must be boolean")
    aliases: dict[tuple[str, str, str], str] = {}
    for x in read(root, "indicator_aliases"):
        key = (x["provider"], x["country"], normalize(x["alias"]))
        target = x["target"]
        if (
            key[0] not in provider_ids
            or key[1] not in countries
            or not key[2]
            or target not in indicator_ids
            or by_indicator[target].country.value != key[1]
            or key in aliases
        ):
            raise ValueError(f"Invalid or duplicate indicator alias: {key}")
        aliases[key] = target
    symbols: dict[tuple[str, str], str] = {}
    for x in read(root, "asset_symbols"):
        symbol_key = (x["provider"], normalize(x["alias"]))
        if (
            symbol_key[0] not in provider_ids
            or not symbol_key[1]
            or x["target"] not in asset_ids
            or symbol_key in symbols
        ):
            raise ValueError(f"Invalid or duplicate asset alias: {symbol_key}")
        symbols[symbol_key] = x["target"]
    return Catalog(
        indicators,
        assets,
        providers,
        tuple(sorted(countries)),
        tuple(sorted(currencies)),
        aliases,
        symbols,
    )
