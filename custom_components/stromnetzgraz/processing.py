"""Pure data processing for Stromnetz Graz readings (no Home Assistant imports, unit-testable)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo

QUARTER = timedelta(minutes=15)


def parse_time(value: str) -> datetime:
    """Portal timestamps: '...Z' = UTC; naive ones are treated as UTC as well."""
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def ceil_quarter(t: datetime) -> datetime:
    """Round up to the next quarter hour (the portal rejects requests starting before
    readingsAvailableSince, see upstream issue dreautall/ha-stromnetzgraz#31)."""
    floored = t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0)
    return floored if floored == t else floored + QUARTER


def floor_quarter(t: datetime) -> datetime:
    return t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0)


def parse_quarters(readings: list[dict]) -> dict[datetime, float]:
    """Valid 15-min consumption values in kWh, keyed by the interval END (UTC)."""
    out: dict[datetime, float] = {}
    for r in readings:
        for v in r.get("readingValues") or []:
            if v.get("readingType") == "CONSUMP" and v.get("readingState") == "Valid" and v.get("value") is not None:
                out[parse_time(r["readTime"])] = float(v["value"])
    return out


def parse_meter_readings(readings: list[dict]) -> list[tuple[datetime, float]]:
    """Valid absolute meter readings (kWh), oldest first."""
    out = []
    for r in readings:
        for v in r.get("readingValues") or []:
            if v.get("readingType") == "MR" and v.get("readingState") == "Valid" and v.get("value") is not None:
                out.append((parse_time(r["readTime"]), float(v["value"])))
    return sorted(out)


@dataclass
class HourStat:
    kwh: float
    kw_max: float
    kw_min: float
    kw_mean: float


def hourly(quarters: dict[datetime, float]) -> dict[datetime, HourStat]:
    """Aggregate quarters into hours (UTC, keyed by hour START). 15-min power = kWh x 4."""
    buckets: dict[datetime, list[float]] = {}
    for end, kwh in quarters.items():
        hour = (end - QUARTER).replace(minute=0, second=0, microsecond=0)
        buckets.setdefault(hour, []).append(kwh)
    return {
        h: HourStat(
            kwh=round(sum(v), 6),
            kw_max=round(max(v) * 4, 4),
            kw_min=round(min(v) * 4, 4),
            kw_mean=round(sum(v) * 4 / len(v), 4),
        )
        for h, v in sorted(buckets.items())
    }


def daily(quarters: dict[datetime, float], tz: tzinfo) -> dict[date, tuple[float, int]]:
    """Local-day totals: date -> (kWh, number of quarters)."""
    out: dict[date, list] = {}
    for end, kwh in quarters.items():
        d = (end - QUARTER).astimezone(tz).date()
        acc = out.setdefault(d, [0.0, 0])
        acc[0] += kwh
        acc[1] += 1
    return {d: (round(v[0], 6), v[1]) for d, v in out.items()}


def monthly_peaks(quarters: dict[datetime, float], tz: tzinfo) -> dict[str, dict]:
    """Highest 15-min power per local month: 'YYYY-MM' -> {'kw', 'start', 'end'} (ISO, local)."""
    out: dict[str, dict] = {}
    for end, kwh in quarters.items():
        start_local = (end - QUARTER).astimezone(tz)
        key = start_local.strftime("%Y-%m")
        kw = round(kwh * 4, 4)
        if key not in out or kw > out[key]["kw"]:
            out[key] = {"kw": kw, "start": start_local.isoformat(), "end": end.astimezone(tz).isoformat()}
    return out


def merge_days(stored: dict[str, list], new: dict[date, tuple[float, int]], fetch_start: datetime,
               tz: tzinfo) -> None:
    """Update stored daily totals in place. A day is replaced only if the fetch window covered
    it completely (days cut off at the window start keep their stored value)."""
    for d, (kwh, n) in new.items():
        day_start = datetime(d.year, d.month, d.day, tzinfo=tz)
        if day_start >= fetch_start or d.isoformat() not in stored:
            stored[d.isoformat()] = [kwh, n]


def merge_peaks(stored: dict[str, dict], new: dict[str, dict]) -> None:
    for month, p in new.items():
        if month not in stored or p["kw"] > stored[month]["kw"]:
            stored[month] = p
