"""Read-only REST adapters; explicit authorization for external data."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlencode

import httpx

from mmis.domain.enums import Unit
from mmis.domain.value_objects import DateTimeUTC, EconomicValue
from mmis.infrastructure.catalogs.loader import Catalog, normalize
from mmis.infrastructure.catalogs.units import scale_value
from mmis.infrastructure.providers.http import HttpClient
from mmis.infrastructure.providers.registry import ProviderCapabilities
from mmis.infrastructure.providers.resilience import QuotaExceeded

SMT_URL = "https://showmytrades.com/api/public/calendar/v1"
SMT_CREDIT = "https://showmytrades.com/tools/economic-calendar"
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class CalendarRow:
    provider: str
    external_id: str
    code: str
    scheduled: DateTimeUTC
    observed: DateTimeUTC
    period: str | None
    previous: EconomicValue | None
    forecast: EconomicValue | None
    actual: EconomicValue | None
    status: str = "scheduled"
    mode: str = "fixture"


@dataclass(frozen=True)
class CalendarBatch:
    rows: tuple[CalendarRow, ...]
    skipped: int


def stamp(raw: str) -> DateTimeUTC:
    return DateTimeUTC(datetime.fromisoformat(raw))


def number(raw: str | None, unit: Unit) -> EconomicValue | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise TypeError("Expected numeric string")
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?|\+\d+(?:\.\d+)?)([%KMB]?)", raw.strip())
    if match is None:
        raise ValueError("Unsupported numeric format")
    value, suffix = match.groups()
    if (suffix == "%") != (unit == Unit.PERCENT):
        raise ValueError("Percent unit mismatch")
    return scale_value(Decimal(value), unit, suffix if suffix in ("K", "M", "B") else "1")


def load_aliases(path: Path) -> dict[tuple[str, str, str], str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError("Aliases must be an array")
    result: dict[tuple[str, str, str], str] = {}
    for row in data:
        key = (row["provider"], row["currency"], normalize(row["title"]))
        if key in result or row["approved"] is not True:
            raise ValueError("Duplicate or unapproved alias")
        result[key] = str(row["target"])
    return result


def parse_calendar(
    payload: bytes,
    provider: str,
    catalog: Catalog,
    aliases: dict[tuple[str, str, str], str],
    observed: DateTimeUTC,
    *,
    mode: str = "fixture",
) -> CalendarBatch:
    if len(payload) > MAX_BYTES or mode not in ("fixture", "live"):
        raise ValueError("Invalid payload size or mode")
    data: Any = json.loads(payload)
    if provider == "showmytrades":
        records = data["events"]
        if not isinstance(records, list):
            raise TypeError("Calendar events must be an array")
        if type(data["count"]) is not int or data["count"] != len(records):
            raise ValueError("Calendar count mismatch")
    elif provider == "forex_factory":
        records = data
    else:
        raise ValueError("Unsupported provider")
    if not isinstance(records, list):
        raise TypeError("Calendar must be an array")
    if len(records) > 10000:
        raise ValueError("Too many calendar rows")
    indicators = {i.code.value: i for i in catalog.indicators}
    rows: dict[str, CalendarRow] = {}
    skipped = 0
    for entry in records:
        currency = entry["currency"] if provider == "showmytrades" else entry["country"]
        code = aliases.get((provider, currency, normalize(entry["title"])))
        if code is None:
            skipped += 1
            continue
        indicator = indicators[code]
        if indicator.currency.value != currency:
            raise ValueError("Mapped currency mismatch")
        scheduled = stamp(entry["time"] if provider == "showmytrades" else entry["date"])
        period = None
        status = "scheduled"
        if provider == "showmytrades":
            if (
                type(entry["ts"]) is not int
                or datetime.fromtimestamp(entry["ts"], UTC) != scheduled.value
            ):
                raise ValueError("Inconsistent calendar timestamp")
            external_id = entry["id"]
            status = entry["status"]
            if status not in ("scheduled", "moved", "tentative"):
                raise ValueError("Unsupported calendar status")
            period = entry.get("period") or None
            if period is not None and not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
                raise ValueError("Invalid reference period")
            if indicator.frequency.value != "monthly":
                period = None
        else:
            external_id = f"{currency}:{normalize(entry['title'])}:{scheduled.value.isoformat()}"
        if not isinstance(external_id, str) or not external_id:
            raise ValueError("Missing external ID")
        row = CalendarRow(
            provider,
            external_id,
            code,
            scheduled,
            observed,
            period,
            number(entry.get("previous"), indicator.unit),
            number(entry.get("forecast"), indicator.unit),
            number(entry.get("actual"), indicator.unit) if provider == "showmytrades" else None,
            status,
            mode,
        )
        if row.actual is not None and scheduled.value > observed.value:
            raise ValueError("Actual observed before scheduled event")
        if external_id in rows and rows[external_id] != row:
            raise ValueError("Conflicting external ID")
        rows[external_id] = row
    return CalendarBatch(tuple(rows.values()), skipped)


class ForexFactoryProvider:
    """Authorized local export only; no scraping or automatic download."""

    id = "forex_factory"
    capabilities = ProviderCapabilities(releases=False)

    def __init__(self, path: Path):
        self.path = path

    def fetch(self, start: DateTimeUTC, end: DateTimeUTC) -> bytes:
        if start.value >= end.value:
            raise ValueError("Invalid interval")
        with self.path.open("rb") as stream:
            payload = stream.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("Export too large")
        return payload


class RetryAfterPolicy:
    """Response hook for 429; no immediate retry, even on malformed headers."""

    def __init__(
        self,
        clock: Callable[[], float] = monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.clock = clock
        self.wall_clock = wall_clock
        self.until = float("-inf")

    def observe(self, response: httpx.Response) -> None:
        if response.status_code != 429:
            return
        raw = response.headers.get("Retry-After", "")
        delay = 900.0
        try:
            if raw.isascii() and raw.isdecimal():
                delay = max(delay, float(int(raw)))
            elif raw:
                target = parsedate_to_datetime(raw)
                if target.tzinfo is not None:
                    delay = max(delay, (target - self.wall_clock()).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
        self.until = max(self.until, self.clock() + delay)


class ShowMyTradesProvider:
    id = "showmytrades"
    capabilities = ProviderCapabilities()

    def __init__(
        self,
        http: HttpClient,
        *,
        authorized: bool = False,
        clock: Callable[[], float] = monotonic,
        retry_after: RetryAfterPolicy | None = None,
    ):
        self.http = http
        self.authorized = authorized
        self.clock = clock
        self.next_request = float("-inf")
        self.retry_after = retry_after

    def fetch(self, start: DateTimeUTC, end: DateTimeUTC) -> bytes:
        if not self.authorized:
            raise ValueError("Live REST access requires explicit authorization")
        if start.value >= end.value:
            raise ValueError("Invalid interval")
        # Fixed forward window; not a historical API. Caller filters returned rows.
        blocked_until = self.retry_after.until if self.retry_after is not None else float("-inf")
        if self.clock() < max(self.next_request, blocked_until):
            raise QuotaExceeded("Calendar polling cooldown active")
        self.next_request = self.clock() + 900
        return self.http.get(
            SMT_URL + "?" + urlencode({"currency": "USD", "impact": "all", "days": 7})
        )


def inventory(payload: bytes) -> list[dict[str, str]]:
    """Metadata-only inventory for reviewing aliases; never saves the feed."""
    if len(payload) > MAX_BYTES:
        raise ValueError("Payload too large")
    data = json.loads(payload)
    rows = data["events"]
    if not isinstance(rows, list):
        raise TypeError("Calendar events must be an array")
    if data["count"] != len(rows) or len(rows) > 10000:
        raise ValueError("Invalid inventory count")
    pairs = {(str(r["currency"]), str(r["title"])) for r in rows}
    return [{"currency": c, "title": t} for c, t in sorted(pairs)]
