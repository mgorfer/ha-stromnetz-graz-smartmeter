"""Tests for the pure data processing (no Home Assistant required)."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from stromnetzgraz import processing as P

UTC = timezone.utc
VIENNA = ZoneInfo("Europe/Vienna")


def reading(read_time: str, kwh, state="Valid", rtype="CONSUMP"):
    return {"readTime": read_time, "readingValues": [{"readingType": rtype, "readingState": state, "value": kwh, "unit": "KWH"}]}


def quarters_from(start: datetime, values: list[float]) -> dict[datetime, float]:
    """values for consecutive quarters; keys are interval ENDs like the portal's readTime"""
    return {start + P.QUARTER * (i + 1): v for i, v in enumerate(values)}


def test_parse_time_utc_and_naive():
    assert P.parse_time("2026-10-23T16:00:00Z") == datetime(2026, 10, 23, 16, tzinfo=UTC)
    assert P.parse_time("2026-10-23T15:40:13") == datetime(2026, 10, 23, 15, 40, 13, tzinfo=UTC)


def test_ceil_quarter_never_before_available_since():
    # upstream issue #31: requests starting before readingsAvailableSince are rejected
    since = datetime(2026, 10, 23, 15, 40, 13, tzinfo=UTC)
    assert P.ceil_quarter(since) == datetime(2026, 10, 23, 15, 45, tzinfo=UTC)
    assert P.ceil_quarter(since) >= since
    exact = datetime(2026, 10, 23, 16, 0, tzinfo=UTC)
    assert P.ceil_quarter(exact) == exact


def test_parse_quarters_keeps_only_valid_consumption():
    rs = [
        reading("2026-12-07T23:00:00Z", 0.01),
        reading("2026-12-07T23:15:00Z", None, state="NotAvailable"),
        reading("2026-12-07T23:30:00Z", 4100.0, rtype="MR", state="NotAvailable"),
    ]
    q = P.parse_quarters(rs)
    assert q == {datetime(2026, 12, 7, 23, tzinfo=UTC): 0.01}
    assert P.parse_meter_readings(rs) == []
    assert P.parse_meter_readings([reading("2026-12-07T23:00:00Z", 4100.5, rtype="MR")]) == [
        (datetime(2026, 12, 7, 23, tzinfo=UTC), 4100.5)]


def test_hourly_buckets_by_interval_start_and_power():
    q = quarters_from(datetime(2026, 11, 21, 9, tzinfo=UTC), [0.1, 0.731, 0.2, 0.062])
    h = P.hourly(q)
    assert list(h) == [datetime(2026, 11, 21, 9, tzinfo=UTC)]  # quarter ending 10:00 belongs to 09:00
    stat = h[datetime(2026, 11, 21, 9, tzinfo=UTC)]
    assert stat.kwh == 1.093
    assert stat.kw_max == 2.924          # 0.731 kWh in 15 min = 2.924 kW
    assert stat.kw_min == 0.248
    assert stat.kw_mean == 1.093


def test_daily_handles_dst_change_and_local_days():
    # 25 Oct 2026: Vienna switches from CEST to CET, the local day has 25 hours = 100 quarters
    start = datetime(2026, 10, 25, 0, tzinfo=VIENNA).astimezone(UTC)
    q = quarters_from(start, [0.01] * 100)
    d = P.daily(q, VIENNA)
    assert d == {date(2026, 10, 25): (1.0, 100)}


def test_monthly_peaks_use_local_month_and_interval():
    # quarter 23:45–00:00 UTC on 31 Oct is 00:45–01:00 local on 1 Nov
    q = {
        datetime(2026, 11, 1, 0, 0, tzinfo=UTC): 0.6,   # 2.4 kW, local 01:00 → November
        datetime(2026, 10, 31, 12, 0, tzinfo=UTC): 0.5,  # 2.0 kW, October
    }
    p = P.monthly_peaks(q, VIENNA)
    assert p["2026-11"]["kw"] == 2.4 and p["2026-11"]["start"].startswith("2026-11-01T00:45")
    assert p["2026-10"]["kw"] == 2.0


def test_merge_days_keeps_partially_covered_day():
    stored = {"2026-12-04": [9.0, 96], "2026-12-05": [5.0, 96]}
    fetch_start = datetime(2026, 12, 5, 12, tzinfo=VIENNA)  # 5 Dec only partly in the window
    new = {date(2026, 12, 5): (2.0, 48), date(2026, 12, 6): (8.9, 96)}
    P.merge_days(stored, new, fetch_start, VIENNA)
    assert stored["2026-12-05"] == [5.0, 96]   # partial window must not overwrite the full day
    assert stored["2026-12-06"] == [8.9, 96]
    assert stored["2026-12-04"] == [9.0, 96]


def test_merge_peaks_only_raises():
    stored = {"2026-11": {"kw": 2.924, "start": "a", "end": "b"}}
    P.merge_peaks(stored, {"2026-11": {"kw": 2.5, "start": "c", "end": "d"}, "2026-12": {"kw": 2.088, "start": "e", "end": "f"}})
    assert stored["2026-11"]["kw"] == 2.924 and stored["2026-12"]["kw"] == 2.088


def test_jwt_expiry_without_verification():
    import base64
    import json
    from stromnetzgraz.api import _jwt_expiry
    body = base64.urlsafe_b64encode(json.dumps({"exp": 1796700000}).encode()).decode().rstrip("=")
    assert _jwt_expiry(f"x.{body}.y") == 1796700000
    assert _jwt_expiry("not-a-jwt") == 0.0
