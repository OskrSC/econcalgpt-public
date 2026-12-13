"""Official series snapshots; observation time is not publication time."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from mmis.domain.enums import Unit
from mmis.domain.value_objects import DateTimeUTC, EconomicValue
from mmis.infrastructure.providers.http import HttpClient


@dataclass(frozen=True)
class SeriesSpec:
    provider: str
    series: str
    code: str
    frequency: str
    transform: str
    adjustment: str
    unit: Unit
    quantum: Decimal
    line: str = ""


@dataclass(frozen=True)
class OfficialObservation:
    spec: SeriesSpec
    period: str
    value: EconomicValue
    observed: DateTimeUTC
    mode: str
    vintage: date | None = None


def load_specs(path: Path) -> dict[str, SeriesSpec]:
    result: dict[str, SeriesSpec] = {}
    for key, row in json.loads(path.read_text(encoding="utf-8")).items():
        result[key] = SeriesSpec(
            **{**row, "unit": Unit(row["unit"]), "quantum": Decimal(row["quantum"])}
        )
    return result


def request_url(spec: SeriesSpec, key: str = "") -> str:
    """Build only fixed-provider URLs. Never print the resulting URL."""
    if spec.provider != "bls" and not key:
        raise ValueError("API key required")
    if spec.provider == "bls":
        if not re.fullmatch(r"[A-Z0-9]+", spec.series):
            raise ValueError("Invalid BLS series")
        return "https://api.bls.gov/publicAPI/v2/timeseries/data/" + spec.series
    if spec.provider == "bea":
        params = {
            "UserID": key,
            "method": "GetData",
            "datasetname": "NIPA",
            "TableName": spec.series,
            "Frequency": "M",
            "Year": f"{datetime.now(UTC).year - 1},{datetime.now(UTC).year}",
            "ResultFormat": "JSON",
        }
        return "https://apps.bea.gov/api/data/?" + urlencode(params)
    if spec.provider == "eia":
        if not re.fullmatch(r"[A-Z0-9.]+", spec.series):
            raise ValueError("Invalid EIA series")
        return (
            "https://api.eia.gov/v2/seriesid/"
            + spec.series
            + "?"
            + urlencode(
                {
                    "api_key": key,
                    "start": (datetime.now(UTC).date() - timedelta(days=90)).isoformat(),
                    "length": 100,
                }
            )
        )
    if spec.provider in {"fred", "fed"}:
        return "https://api.stlouisfed.org/fred/series/observations?" + urlencode(
            {
                "series_id": spec.series,
                "api_key": key,
                "file_type": "json",
                "limit": 100,
                "sort_order": "desc",
                "units": "lin",
            }
        )
    raise ValueError("Unknown official provider")


def fetch(http: HttpClient, spec: SeriesSpec, key: str = "", *, authorized: bool = False) -> bytes:
    if not authorized:
        raise ValueError("Explicit live authorization required")
    return http.get(request_url(spec, key))


def numeric(raw: Any) -> Decimal | None:
    if raw is None or raw in ("", ".", "NA", "(NA)"):
        return None
    if isinstance(raw, bool) or not isinstance(raw, (str, int, Decimal)):
        raise TypeError("Invalid official numeric value")
    text = str(raw)
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        raise ValueError("Invalid official numeric format")
    return Decimal(text.replace(",", ""))


def extract(payload: bytes, spec: SeriesSpec) -> list[tuple[str, Decimal | None, date | None]]:
    if len(payload) > 2_000_000:
        raise ValueError("Official payload too large")
    data = json.loads(payload, parse_float=Decimal)
    rows: list[tuple[str, Decimal | None, date | None]] = []
    if spec.provider == "bls":
        if data["status"] != "REQUEST_SUCCEEDED":
            raise ValueError("BLS request failed")
        series = data["Results"]["series"]
        if len(series) != 1 or series[0]["seriesID"] != spec.series:
            raise ValueError("BLS series mismatch")
        for item in series[0]["data"]:
            if re.fullmatch(r"M(?:0[1-9]|1[0-2])", item["period"]):
                rows.append((item["year"] + "-" + item["period"][1:], numeric(item["value"]), None))
    elif spec.provider == "bea":
        for item in data["BEAAPI"]["Results"]["Data"]:
            if str(item["LineNumber"]) != spec.line:
                continue
            if (
                item["TableName"] != spec.series
                or item["UNIT_MULT"] != "0"
                or item["CL_UNIT"] != "Index Numbers"
            ):
                raise ValueError("BEA metadata mismatch")
            period = item["TimePeriod"].replace("M", "-")
            rows.append((period, numeric(item["DataValue"]), None))
    elif spec.provider == "eia":
        response = data["response"]
        items = response["data"]
        if int(response["total"]) != len(items):
            raise ValueError("Incomplete EIA response")
        for item in items:
            if item["series"] != spec.series.split(".")[1] or item["units"] != "MBBL":
                raise ValueError("EIA metadata mismatch")
            rows.append((item["period"], numeric(item["value"]), None))
    elif spec.provider in {"fred", "fed"}:
        if data["units"] != "lin":
            raise ValueError("FRED transformed response")
        for item in data["observations"]:
            period = item["date"]
            if spec.frequency == "monthly":
                if date.fromisoformat(period).day != 1:
                    raise ValueError("FRED monthly period mismatch")
                period = period[:7]
            rows.append(
                (period, numeric(item["value"]), date.fromisoformat(item["realtime_start"]))
            )
    else:
        raise ValueError("Unsupported official provider")
    return rows


def period_date(period: str, frequency: str) -> date:
    if frequency == "monthly" and re.fullmatch(r"\d{4}-\d{2}", period):
        return date.fromisoformat(period + "-01")
    if frequency in {"weekly", "daily"} and re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
        return date.fromisoformat(period)
    raise ValueError("Invalid official period")


def normalize_series(
    payload: bytes, spec: SeriesSpec, observed: DateTimeUTC, *, mode: str = "fixture"
) -> tuple[OfficialObservation, ...]:
    if mode not in {"fixture", "live"} or spec.quantum <= 0:
        raise ValueError("Invalid normalization configuration")
    points: dict[date, tuple[Decimal | None, date | None]] = {}
    for period, value, vintage in extract(payload, spec):
        when = period_date(period, spec.frequency)
        if when > observed.value.date() or (
            vintage is not None and vintage > observed.value.date()
        ):
            raise ValueError("Future observation or vintage")
        if when in points and points[when] != (value, vintage):
            raise ValueError("Conflicting points; one snapshot vintage required")
        points[when] = (value, vintage)
    result = []
    for when, (value, vintage) in sorted(points.items()):
        if value is None:
            continue
        with localcontext() as ctx:
            ctx.prec = 40
            if spec.transform == "level":
                transformed = value
            else:
                if spec.frequency == "monthly":
                    months = 12 if spec.transform == "yoy" else 1
                    idx = when.year * 12 + when.month - 1 - months
                    prior = date(idx // 12, idx % 12 + 1, 1)
                elif spec.frequency == "weekly" and spec.transform == "difference_k":
                    prior = when - timedelta(days=7)
                else:
                    raise ValueError("Unsupported transformation")
                previous, prior_vintage = points.get(prior, (None, None))
                if previous is None:
                    continue
                if vintage != prior_vintage:
                    raise ValueError("Mixed vintage transformation")
                if spec.transform == "difference_k":
                    transformed = (value - previous) * 1000
                elif spec.transform in {"mom", "yoy"}:
                    if previous <= 0 or value <= 0:
                        raise ValueError("Nonpositive index")
                    transformed = (value / previous - 1) * 100
                else:
                    raise ValueError("Unknown transformation")
            normalized = transformed.quantize(spec.quantum, rounding=ROUND_HALF_UP)
        period = when.isoformat()[:7] if spec.frequency == "monthly" else when.isoformat()
        result.append(
            OfficialObservation(
                spec, period, EconomicValue(normalized, spec.unit), observed, mode, vintage
            )
        )
    return tuple(result)
