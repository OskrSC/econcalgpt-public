"""Deterministic headline heuristics, not a trained sentiment model."""

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from hashlib import sha256
from urllib.parse import unquote_plus, urlsplit, urlunsplit

from mmis.domain.enums import ImpactDirection, NewsCategory
from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.catalogs.loader import Catalog
from mmis.infrastructure.providers.news import NewsObservation, article_url, text

D = Decimal
VERSION = "1.0.0"
TOPICS = (
    (
        NewsCategory.MONETARY,
        ("federal reserve", "fed", "interest rates", "monetary", "fomc", "tasas de interes"),
    ),
    (NewsCategory.ENERGY, ("oil", "crude", "opec", "petroleo", "inventarios de crudo")),
    (
        NewsCategory.MACRO,
        ("employment", "inflation", "payrolls", "gdp", "inflacion", "empleo", "unemployment"),
    ),
    (NewsCategory.GEOPOLITICAL, ("tariffs", "sanctions", "trade war", "aranceles", "sanciones")),
    (NewsCategory.CORPORATE, ("earnings", "merger", "acquisition", "resultados empresariales")),
)
ALIASES = (
    ("AAPL", ("apple inc", "$aapl", "aapl")),
    ("NVDA", ("nvidia", "nvda")),
    ("MSFT", ("microsoft", "msft")),
    ("AMD", ("advanced micro devices", "amd")),
    ("XAUUSD", ("gold", "oro", "xauusd")),
    ("WTI", ("wti", "west texas intermediate")),
    ("BRENT", ("brent",)),
    ("DXY", ("dollar index", "dxy")),
    ("SPY", ("spy", "spdr s&p 500")),
    ("QQQ", ("qqq", "invesco qqq")),
    ("EURUSD", ("eurusd", "eur/usd")),
    ("US10Y", ("10 year treasury yield", "us10y")),
)
RELATED = {
    NewsCategory.MONETARY: ("DXY", "QQQ", "XAUUSD", "US10Y"),
    NewsCategory.MACRO: ("SPY", "DXY", "US10Y"),
    NewsCategory.ENERGY: ("WTI", "BRENT", "XLE"),
}
TRACKING = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid"}
)


def tokens(value: str) -> tuple[str, ...]:
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c)
    )
    return tuple(re.findall(r"[^\W_]+", plain))


def contains(words: tuple[str, ...], phrase: str) -> bool:
    pattern = tokens(phrase)
    return any(words[i : i + len(pattern)] == pattern for i in range(len(words) - len(pattern) + 1))


def canonical_url(url: str) -> str:
    p = urlsplit(article_url(url))
    # Preserve remaining raw parameters and order; do not merge HTTP and HTTPS.
    query = "&".join(
        q for q in p.query.split("&") if unquote_plus(q.split("=", 1)[0]).casefold() not in TRACKING
    )
    return urlunsplit((p.scheme, p.netloc.lower(), p.path, query, ""))


def similarity(a: str, b: str) -> Decimal:
    x, y = set(tokens(a)), set(tokens(b))
    with localcontext() as ctx:
        ctx.prec = 28
        return D(len(x & y)) / D(len(x | y)) if x or y else D(0)


@dataclass(frozen=True)
class NewsPolicy:
    weights: tuple[Decimal, ...] = (D(".30"), D(".35"), D(".20"), D(".15"))
    threshold: Decimal = field(default_factory=lambda: D(".85"))
    window_hours: int = 24

    def __post_init__(self) -> None:
        if (
            len(self.weights) != 4
            or any(not x.is_finite() or x < 0 for x in self.weights)
            or sum(self.weights) != 1
        ):
            raise ValueError("Invalid relevance weights")
        if (
            not self.threshold.is_finite()
            or not D(".5") <= self.threshold <= 1
            or not 1 <= self.window_hours <= 168
        ):
            raise ValueError("Invalid clustering policy")


@dataclass(frozen=True)
class NewsAnalysis:
    observation: NewsObservation
    category: NewsCategory
    matched_terms: tuple[str, ...]
    direct_assets: tuple[str, ...]
    related_assets: tuple[str, ...]
    dimensions: tuple[Decimal, ...]
    relevance: Decimal
    direction: ImpactDirection
    explanation_es: str


@dataclass(frozen=True)
class NewsCluster:
    id: str
    members: tuple[NewsAnalysis, ...]
    representative: NewsAnalysis


@dataclass(frozen=True)
class NewsIntelligenceReport:
    mode: str
    cutoff: DateTimeUTC
    policy: NewsPolicy
    rule_version: str
    clusters: tuple[NewsCluster, ...]
    excluded_future: int
    undated: int


def classify(
    item: NewsObservation, catalog: Catalog, cutoff: DateTimeUTC, policy: NewsPolicy
) -> NewsAnalysis:
    if item.observed.value > cutoff.value or any(
        t is not None and t.value > item.observed.value for t in (item.published, item.indexed)
    ):
        raise ValueError("Invalid temporal evidence")
    words = tokens(text(item.title))
    matches = [
        (category, tuple(term for term in terms if contains(words, term)))
        for category, terms in TOPICS
    ]
    count = max(len(terms) for _, terms in matches)
    winners = [(category, terms) for category, terms in matches if len(terms) == count]
    category, terms = winners[0] if count and len(winners) == 1 else (NewsCategory.OTHER, ())
    allowed = {asset.symbol.value for asset in catalog.assets}
    direct = tuple(
        sorted(
            s
            for s, aliases in ALIASES
            if s in allowed and any(contains(words, alias) for alias in aliases)
        )
    )
    related = tuple(sorted(set(RELATED.get(category, ())) & allowed - set(direct)))
    # Provider name alone is not proof of publisher authority.
    authority = (
        D(1)
        if item.provider == "rss"
        and urlsplit(article_url(item.url)).hostname == "www.federalreserve.gov"
        else D(".5")
    )
    with localcontext() as ctx:
        ctx.prec = 28
        freshness = D(0)
        if item.published is not None:
            elapsed = cutoff.value - item.published.value
            seconds = D(elapsed.days * 86400 + elapsed.seconds) + D(elapsed.microseconds) / D(
                1000000
            )
            freshness = max(D(0), D(1) - seconds / D(policy.window_hours * 3600))
        dimensions = (
            D(1) if terms else D(0),
            D(1) if direct else D(".5") if related else D(0),
            authority,
            freshness,
        )
        relevance = (
            100 * sum((w * v for w, v in zip(policy.weights, dimensions, strict=True)), D(0))
        ).quantize(D(".01"))
    explanation = "Coincidencia textual y asociaciones temáticas; no permiten inferir una dirección de mercado."
    return NewsAnalysis(
        item,
        category,
        terms,
        direct,
        related,
        dimensions,
        relevance,
        ImpactDirection.CONTEXTUAL if direct or related else ImpactDirection.UNKNOWN,
        explanation,
    )


def near(a: NewsAnalysis, b: NewsAnalysis, policy: NewsPolicy) -> bool:
    x, y = a.observation, b.observation
    if x.published is None or y.published is None:
        return False
    if abs((x.published.value - y.published.value).total_seconds()) > policy.window_hours * 3600:
        return False
    if canonical_url(x.url) == canonical_url(y.url):
        return True
    # Preserve numeric and negation/direction token differences to avoid merging opposite claims.
    guards = {
        "no",
        "not",
        "never",
        "rise",
        "rises",
        "fall",
        "falls",
        "up",
        "down",
        "increase",
        "decrease",
        "sube",
        "baja",
        "aumenta",
        "disminuye",
    }

    def signature(title: str) -> set[str]:
        return {t for t in tokens(title) if any(c.isdigit() for c in t) or t in guards}

    return (
        a.category == b.category
        and a.category != NewsCategory.OTHER
        and signature(x.title) == signature(y.title)
        and similarity(x.title, y.title) >= policy.threshold
    )


def analyze_news(
    items: tuple[NewsObservation, ...],
    catalog: Catalog,
    cutoff: DateTimeUTC,
    *,
    mode: str = "fixture",
    policy: NewsPolicy = NewsPolicy(),
) -> NewsIntelligenceReport:
    if mode not in {"fixture", "live"} or any(x.mode != mode for x in items) or len(items) > 1000:
        raise ValueError("Invalid batch or mixed mode")
    unique: dict[tuple[str, str], NewsObservation] = {}
    excluded = 0
    for item in items:
        if item.observed.value > cutoff.value:
            excluded += 1
            continue
        key = (item.provider, article_url(item.url))
        if key in unique and unique[key] != item:
            raise ValueError("Conflicting observation")
        unique[key] = item
    analyses = [classify(x, catalog, cutoff, policy) for _, x in sorted(unique.items())]
    groups: list[list[NewsAnalysis]] = []
    for analysis in analyses:
        for group in groups:
            if all(near(analysis, member, policy) for member in group):
                group.append(analysis)
                break
        else:
            groups.append([analysis])
    clusters = []
    for group in groups:
        representative = min(
            group, key=lambda x: (-x.relevance, x.observation.provider, x.observation.url)
        )
        identity = sha256(
            repr((mode, tuple((x.observation.provider, x.observation.url) for x in group))).encode()
        ).hexdigest()
        clusters.append(NewsCluster(identity, tuple(group), representative))
    return NewsIntelligenceReport(
        mode,
        cutoff,
        policy,
        VERSION,
        tuple(sorted(clusters, key=lambda x: (-x.representative.relevance, x.id))),
        excluded,
        sum(x.observation.published is None for x in analyses),
    )
