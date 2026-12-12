"""Strict reader for read-only MQL5 calendar snapshots."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from mmis.domain.value_objects import DateTimeUTC
from mmis.infrastructure.providers.registry import ProviderCapabilities
from mmis.infrastructure.providers.resilience import TemporaryProviderError

MISSING = -(2**63)
MAX_BYTES = 4_000_000


def decode_number(raw: str) -> Decimal | None:
    number = int(raw)
    if not MISSING <= number < 2**63:
        raise ValueError("Invalid MQL5 signed integer")
    return None if number == MISSING else Decimal(number).scaleb(-6)


def server_time(raw: int, zone: str) -> DateTimeUTC:
    """MQL5 wall-clock epoch; reject ambiguous or nonexistent DST times."""
    wall = datetime.fromtimestamp(raw, UTC).replace(tzinfo=None)
    tz = ZoneInfo(zone)
    candidates = {
        wall.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        for fold in (0, 1)
        if wall.replace(tzinfo=tz, fold=fold).astimezone(UTC).astimezone(tz).replace(tzinfo=None)
        == wall
    }
    if len(candidates) != 1:
        raise ValueError("Ambiguous or nonexistent server time")
    return DateTimeUTC(candidates.pop())


@dataclass(frozen=True)
class MT5Row:
    value_id: str
    event_id: str
    country: str
    code: str
    name: str
    scheduled: int
    period: int
    revision: int
    unit: str
    multiplier: str
    time_mode: str
    importance: str
    actual: Decimal | None
    forecast: Decimal | None
    previous: Decimal | None
    revised_previous: Decimal | None


@dataclass(frozen=True)
class Snapshot:
    mode: str
    captured: DateTimeUTC
    start: int
    end: int
    country: str
    rows: tuple[MT5Row, ...]


def parse_snapshot(payload: bytes) -> Snapshot:
    if len(payload) > MAX_BYTES:
        raise ValueError("Snapshot too large")
    lines = payload.decode("utf-8-sig").splitlines()
    if len(lines) < 2:
        raise ValueError("Incomplete snapshot")
    header = lines[0].split("\t")
    if len(header) != 6 or header[0] != "MMIS_MT5_V1" or header[1] not in ("fixture", "live"):
        raise ValueError("Invalid snapshot header")
    captured, start, end = map(int, header[2:5])
    if captured <= 0 or start <= 0 or end <= start or len(header[5]) != 2:
        raise ValueError("Invalid snapshot metadata")
    if lines[-1] != f"END\t{len(lines) - 2}" or len(lines) - 2 > 10000:
        raise ValueError("Incomplete snapshot or row count mismatch")
    rows: dict[str, MT5Row] = {}
    for line in lines[1:-1]:
        f = line.split("\t")
        if len(f) != 17 or f[0] != "R" or f[3] != header[5]:
            raise ValueError("Invalid snapshot row")
        if any(not x.isdecimal() or int(x) <= 0 for x in f[1:3]) or not f[4] or not f[5]:
            raise ValueError("Invalid MT5 identity")
        row = MT5Row(
            f[1],
            f[2],
            f[3],
            f[4],
            f[5],
            int(f[6]),
            int(f[7]),
            int(f[8]),
            f[9],
            f[10],
            f[11],
            f[12],
            decode_number(f[13]),
            decode_number(f[14]),
            decode_number(f[15]),
            decode_number(f[16]),
        )
        if row.revision < 0 or not start <= row.scheduled <= end:
            raise ValueError("Invalid MT5 revision or schedule")
        if row.value_id in rows and rows[row.value_id] != row:
            raise ValueError("Conflicting MT5 value ID")
        rows[row.value_id] = row
    return Snapshot(
        header[1],
        DateTimeUTC(datetime.fromtimestamp(captured, UTC)),
        start,
        end,
        header[5],
        tuple(rows.values()),
    )


class MT5CalendarProvider:
    id = "mt5_calendar"
    capabilities = ProviderCapabilities()

    def __init__(self, path: Path, zone: str, *, live: bool = False, max_age: int = 120):
        self.path = path
        self.zone = zone
        self.live = live
        self.max_age = max_age

    def read(self, now: datetime | None = None) -> tuple[bytes, Snapshot]:
        try:
            with self.path.open("rb") as stream:
                payload = stream.read(MAX_BYTES + 1)
        except OSError:
            raise TemporaryProviderError("MT5 snapshot unavailable") from None
        snapshot = parse_snapshot(payload)
        if snapshot.mode != ("live" if self.live else "fixture"):
            raise ValueError("Snapshot mode mismatch")
        if self.live:
            age = DateTimeUTC(now or datetime.now(UTC)).value - snapshot.captured.value
            if not -timedelta(seconds=5) <= age <= timedelta(seconds=self.max_age):
                raise TemporaryProviderError("MT5 snapshot stale or clock skew")
        return payload, snapshot

    def fetch(self, start: DateTimeUTC, end: DateTimeUTC) -> bytes:
        payload, snapshot = self.read()
        if (
            not server_time(snapshot.start, self.zone).value
            <= start.value
            < end.value
            <= server_time(snapshot.end, self.zone).value
        ):
            raise ValueError("Requested interval not covered by MT5 snapshot")
        return payload
