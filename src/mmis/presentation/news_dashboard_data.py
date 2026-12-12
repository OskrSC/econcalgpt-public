"""Read-only news dashboard presentation, independent of Streamlit."""

import csv
import io
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from mmis.application.domain_dto import to_json
from mmis.application.news_intelligence import (
    NewsAnalysis,
    NewsCluster,
    NewsIntelligenceReport,
    analyze_news,
    tokens,
)
from mmis.domain.enums import NewsCategory
from mmis.infrastructure.catalogs.loader import load_catalog
from mmis.infrastructure.providers.news import PROVIDERS, iso, normalize_news


@dataclass(frozen=True)
class NewsFilters:
    categories: tuple[NewsCategory, ...] = ()
    providers: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    minimum: Decimal = Decimal(0)
    query: str = ""
    include_undated: bool = False
    direct_only: bool = False

    def __post_init__(self) -> None:
        if not self.minimum.is_finite() or not 0 <= self.minimum <= 100:
            raise ValueError("Invalid relevance threshold")
        if not set(self.providers).issubset(PROVIDERS):
            raise ValueError("Unknown provider")


@dataclass(frozen=True)
class ClusterView:
    cluster: NewsCluster
    matches: tuple[NewsAnalysis, ...]


def load_news_dashboard(root: Path) -> NewsIntelligenceReport:
    cutoff = iso("2026-01-09T14:00:00Z")
    items = tuple(
        item
        for provider in PROVIDERS
        for item in normalize_news(
            provider,
            (
                root
                / "data/fixtures/news"
                / (provider + (".xml" if provider == "rss" else ".json"))
            ).read_bytes(),
            cutoff,
        )
    )
    return analyze_news(items, load_catalog(root / "config/catalogs"), cutoff)


def filter_news(report: NewsIntelligenceReport, filters: NewsFilters) -> tuple[ClusterView, ...]:
    query = set(tokens(filters.query))

    def matches(a: NewsAnalysis) -> bool:
        item = a.observation
        assets = a.direct_assets if filters.direct_only else a.direct_assets + a.related_assets
        return (
            (filters.include_undated or item.published is not None)
            and (not filters.categories or a.category in filters.categories)
            and (not filters.providers or item.provider in filters.providers)
            and (not filters.symbols or bool(set(filters.symbols).intersection(assets)))
            and a.relevance >= filters.minimum
            and query.issubset(tokens(item.title + " " + item.source))
        )

    views = []
    for cluster in report.clusters:
        selected = tuple(a for a in cluster.members if matches(a))
        if selected:
            views.append(ClusterView(cluster, selected))
    return tuple(sorted(views, key=lambda v: (-max(a.relevance for a in v.matches), v.cluster.id)))


def category_counts(views: tuple[ClusterView, ...]) -> dict[str, int]:
    return dict(sorted(Counter(a.category.value for v in views for a in v.matches).items()))


def timeline(views: tuple[ClusterView, ...], zone: str) -> dict[str, int]:
    tz = ZoneInfo(zone)
    return dict(
        sorted(
            Counter(
                a.observation.published.value.astimezone(tz).date().isoformat()
                for v in views
                for a in v.matches
                if a.observation.published is not None
            ).items()
        )
    )


def export_selection(report: NewsIntelligenceReport, filters: NewsFilters) -> str:
    return to_json(
        {
            "mode": report.mode,
            "cutoff": report.cutoff,
            "policy": report.policy,
            "rule_version": report.rule_version,
            "filters": filters,
            "selection": filter_news(report, filters),
        }
    )


def csv_selection(report: NewsIntelligenceReport, filters: NewsFilters) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "mode",
            "cutoff_utc",
            "rule_version",
            "cluster_id",
            "provider",
            "title",
            "source",
            "url",
            "published_utc",
            "indexed_utc",
            "observed_utc",
            "category",
            "relevance",
            "direct_assets",
            "related_assets",
            "direction",
        )
    )

    def safe(value: str) -> str:
        # Prevent spreadsheet formulas when opening exported untrusted text.
        return (
            "'" + value
            if value.lstrip().startswith(("=", "+", "-", "@"))
            or value.startswith(("\t", "\r", "\n"))
            else value
        )

    for view in filter_news(report, filters):
        for a in view.matches:
            item = a.observation
            writer.writerow(
                (
                    report.mode,
                    report.cutoff.value.isoformat(),
                    report.rule_version,
                    view.cluster.id,
                    item.provider,
                    safe(item.title),
                    safe(item.source),
                    safe(item.url),
                    item.published.value.isoformat() if item.published else "",
                    item.indexed.value.isoformat() if item.indexed else "",
                    item.observed.value.isoformat(),
                    a.category.value,
                    str(a.relevance),
                    ";".join(a.direct_assets),
                    ";".join(a.related_assets),
                    a.direction.value,
                )
            )
    return output.getvalue()
