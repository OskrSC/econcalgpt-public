"""Bounded news acquisition; article links are metadata, never fetched."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.providers.http import HttpClient

PROVIDERS = ("finnhub", "marketaux", "gdelt", "rss")
HOSTS = frozenset(
    {"finnhub.io", "api.marketaux.com", "api.gdeltproject.org", "www.federalreserve.gov"}
)
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class NewsObservation:
    provider: str
    title: str
    url: str
    source: str
    observed: DateTimeUTC
    published: DateTimeUTC | None
    indexed: DateTimeUTC | None = None
    mode: str = "fixture"


def text(raw: Any, limit: int = 1000) -> str:
    if not isinstance(raw, str):
        raise TypeError("Expected text")
    value = " ".join(raw.split())
    if not value or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid news text")
    return value


def article_url(raw: Any) -> str:
    if not isinstance(raw, str) or len(raw) > 4096 or any(c.isspace() or ord(c) < 32 for c in raw):
        raise ValueError("Invalid article URL")
    p = urlsplit(raw)
    if (
        p.scheme not in {"http", "https"}
        or not p.hostname
        or p.username is not None
        or p.password is not None
        or "\\" in raw
    ):
        raise ValueError("Invalid article URL")
    return urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))


def iso(raw: str) -> DateTimeUTC:
    return DateTimeUTC(datetime.fromisoformat(raw))


def rss_rows(payload: bytes) -> list[dict[str, Any]]:
    # Restrict to UTF-8 and reject DTD/entity declarations before XML parsing.
    xml = payload.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", xml, re.IGNORECASE) or "\x00" in xml:
        raise ValueError("Unsafe XML")
    root = ElementTree.fromstring(xml)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("Expected RSS 2.0 channel")
    return [
        {
            "title": item.findtext("title"),
            "url": item.findtext("link"),
            "date": item.findtext("pubDate"),
        }
        for item in root.findall("./channel/item")
    ]


def normalize_news(
    provider: str, payload: bytes, observed: DateTimeUTC, *, mode: str = "fixture"
) -> tuple[NewsObservation, ...]:
    if provider not in PROVIDERS or mode not in {"fixture", "live"} or len(payload) > MAX_BYTES:
        raise ValueError("Invalid news input")
    if provider == "rss":
        rows = rss_rows(payload)
    else:
        data = json.loads(payload)
        rows = (
            data
            if provider == "finnhub"
            else data["data" if provider == "marketaux" else "articles"]
        )
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("Invalid news rows")
    result: dict[tuple[str, str], NewsObservation] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Expected news object")
        published: DateTimeUTC | None = None
        indexed: DateTimeUTC | None = None
        if provider == "finnhub":
            title, source = row["headline"], row["source"]
            if type(row["datetime"]) is not int:
                raise ValueError("Invalid Unix timestamp")
            published = DateTimeUTC(datetime.fromtimestamp(row["datetime"], UTC))
        elif provider == "marketaux":
            title, source = row["title"], row["source"]
            published = iso(row["published_at"])
        elif provider == "gdelt":
            title, source = row["title"], row["domain"]
            published = None
            indexed = DateTimeUTC(
                datetime.strptime(row["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            )
        else:
            title, source = row["title"], "Federal Reserve"

            published = None

            if row["date"]:
                parsed_date = parsedate_to_datetime(row["date"])

                if parsed_date is None:
                    raise ValueError("Invalid RSS publication timestamp")

                published = DateTimeUTC(parsed_date)
        if any(t is not None and t.value > observed.value for t in (published, indexed)):
            raise ValueError("Future news timestamp")
        item = NewsObservation(
            provider,
            text(title),
            article_url(row["url"]),
            text(source),
            observed,
            published,
            indexed,
            mode,
        )
        key = (provider, item.url)
        if key in result and result[key] != item:
            raise ValueError("Conflicting news observation")
        result[key] = item
    return tuple(sorted(result.values(), key=lambda x: x.url))


def endpoint(provider: str, key: str = "") -> str:
    if provider in {"finnhub", "marketaux"} and not key.strip():
        raise ValueError("API credential required")
    if provider == "finnhub":
        return "https://finnhub.io/api/v1/news?" + urlencode({"category": "general", "token": key})
    if provider == "marketaux":
        return "https://api.marketaux.com/v1/news/all?" + urlencode(
            {"api_token": key, "language": "en", "limit": 3}
        )
    if provider == "gdelt":
        return "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode(
            {
                "query": '("federal reserve" OR inflation OR oil) sourcelang:eng',
                "mode": "artlist",
                "format": "json",
                "timespan": "24h",
                "maxrecords": 25,
            }
        )
    if provider == "rss":
        return "https://www.federalreserve.gov/feeds/press_monetary.xml"
    raise ValueError("Unknown news provider")


def fetch_news(
    http: HttpClient, provider: str, *, authorized: bool = False, key: str = ""
) -> tuple[NewsObservation, ...]:
    if not authorized:
        raise ValueError("Explicit authorization required")
    payload = http.get(endpoint(provider, key))
    return normalize_news(provider, payload, DateTimeUTC(datetime.now(UTC)), mode="live")
