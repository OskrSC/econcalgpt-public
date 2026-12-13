"""Public fixture-only view models. No settings, operational stores or live requests."""

import json
from decimal import Decimal
from pathlib import Path

from mmis.application.impact_engine import MacroRegime
from mmis.application.market_engine import reaction, snapshot
from mmis.application.scenario_engine import ScenarioDefinition, simulate
from mmis.infrastructure.providers.market import load_mappings, normalize_quote
from mmis.infrastructure.providers.rest_calendar import stamp
from mmis.presentation.dashboard_data import field_text, load_dashboard
from mmis.presentation.news_dashboard_data import NewsFilters, filter_news, load_news_dashboard

PAGES = (
    "Inicio",
    "Calendario",
    "Sorpresas",
    "Impacto",
    "Escenarios",
    "Noticias",
    "Mercado",
    "Fuentes y calidad",
)


def market_view(root: Path, age: int = 60):
    catalog = load_dashboard(root).catalog
    mappings = load_mappings(root / "config/market/fixture_mapping.json", catalog, "fixture")
    raw = json.loads((root / "data/fixtures/market/quotes.json").read_text(encoding="utf-8"))
    rows = tuple(
        normalize_quote(
            json.dumps(row).encode(),
            next(m for m in mappings if m.external == row["symbol"]),
            stamp(row["observed"]),
        )
        for row in raw
    )
    cutoff = stamp("2026-01-09T13:35:01Z")
    fresh = snapshot(rows, cutoff, max_age=age)
    result = reaction(
        tuple(r for r in rows if r.mapping.symbol == "EURUSD"),
        stamp("2026-01-09T13:30:00Z"),
        cutoff,
    )
    return rows, fresh, result


def calendar_rows(root: Path):
    data = load_dashboard(root)
    return [
        {
            "Indicador": e.code,
            "Periodo": e.period,
            "UTC": e.scheduled.value.isoformat(),
            "Anterior": field_text(e.previous),
            "Consenso": field_text(e.forecast),
            "Actual": field_text(e.actual),
        }
        for e in data.events
    ]


def scenario(root: Path, forecast: Decimal, shock: Decimal, symbols: tuple[str, ...]):
    data = load_dashboard(root)
    return simulate(
        (ScenarioDefinition("US_CPI_MOM", forecast, shock),),
        symbols,
        tuple(MacroRegime),
        data.catalog,
        data.registry,
    )


def news_rows(root: Path, minimum: int, undated: bool = False):
    report = load_news_dashboard(root)
    views = filter_news(report, NewsFilters(minimum=Decimal(minimum), include_undated=undated))
    return [
        {
            "Titular": a.observation.title,
            "Proveedor": a.observation.provider,
            "Categoría": a.category.value,
            "Relevancia": str(a.relevance),
            "Publicación UTC": a.observation.published.value.isoformat()
            if a.observation.published
            else "N/D",
            "Activos": ", ".join(a.direct_assets + a.related_assets),
        }
        for v in views
        for a in v.matches
    ]
