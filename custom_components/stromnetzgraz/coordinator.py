"""Data coordinator: fetch new readings, keep daily totals/peaks, import long-term statistics."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import aiohttp

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMeanType, StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics, statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import processing as P
from .api import SNGrazApi, SNGrazAuthError, SNGrazError
from .const import (
    CHUNK, CONF_CALIBRATION_DATE, CONF_CALIBRATION_READING, DOMAIN, KEEP_DAYS, OVERLAP, STORAGE_VERSION,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class MeterData:
    """Everything the sensors need for one meter point."""

    meter_point_id: int
    customer_id: int
    name: str
    short_name: str
    opt_state: str | None = None
    customer_interface: str | None = None
    data_since: datetime | None = None
    last_end: datetime | None = None
    last_kwh: float | None = None
    yesterday_kwh: float | None = None
    yesterday_quarters: int = 0
    month_kwh: float | None = None
    peaks: dict[str, dict] = field(default_factory=dict)
    meter_reading: float | None = None
    meter_reading_source: str | None = None


def consumption_statistic_id(mpid: int) -> str:
    return f"{DOMAIN}:energy_consumption_{mpid}"


def peak_statistic_id(mpid: int) -> str:
    return f"{DOMAIN}:peak_power_{mpid}"


class SNGrazCoordinator(DataUpdateCoordinator[dict[int, MeterData]]):
    """Polls the portal a few times a day and imports only what is new (plus a short overlap)."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: SNGrazApi) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=UPDATE_INTERVAL, config_entry=entry)
        self.api = api
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._stored: dict = {}
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        self._stored = await self._store.async_load() or {"meters": {}}

    async def _async_update_data(self) -> dict[int, MeterData]:
        async with self._lock:
            try:
                installations = await self.api.installations()
                result: dict[int, MeterData] = {}
                for inst in installations:
                    for mp in inst.get("meterPoints") or []:
                        meter = MeterData(
                            meter_point_id=mp["meterPointID"],
                            customer_id=inst.get("customerID"),
                            name=mp.get("name") or str(mp["meterPointID"]),
                            short_name=mp.get("shortName") or str(mp["meterPointID"]),
                            opt_state=((mp.get("optState") or {}).get("currentOptState")),
                            customer_interface=((mp.get("customerInterfaceState") or {}).get("currentCustomerInterfaceState")),
                        )
                        await self._update_meter(meter)
                        result[meter.meter_point_id] = meter
            except SNGrazAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (SNGrazError, aiohttp.ClientError, TimeoutError) as err:
                raise UpdateFailed(f"Stromnetz Graz portal: {err}") from err
            await self._store.async_save(self._stored)
            return result

    async def _update_meter(self, meter: MeterData) -> None:
        mpid = meter.meter_point_id
        tz = dt_util.get_default_time_zone()
        st = self._stored["meters"].setdefault(str(mpid), {"days": {}, "peaks": {}})

        meta = await self.api.metadata(mpid)
        since = P.ceil_quarter(P.parse_time(meta["readingsAvailableSince"]))
        meter.data_since = since
        now = P.floor_quarter(dt_util.utcnow())

        # full history once (or after the portal's availability window moved), afterwards incremental
        last_end = datetime.fromisoformat(st["last_end"]) if st.get("last_end") else None
        full = not st.get("backfilled") or st.get("since") != since.isoformat() or last_end is None
        start = since if full else max(since, last_end - OVERLAP)

        readings: list[dict] = []
        t = start
        while t < now:
            readings += await self.api.readings(mpid, t, min(t + CHUNK, now))
            t += CHUNK
        quarters = P.parse_quarters(readings)
        _LOGGER.debug("meter %s: %s quarters from %s (%s)", mpid, len(quarters), start, "full" if full else "incremental")

        if quarters:
            P.merge_days(st["days"], P.daily(quarters, tz), start, tz)
            P.merge_peaks(st["peaks"], P.monthly_peaks(quarters, tz))
            newest = max(quarters)
            st["last_end"] = newest.isoformat()
            st["last_kwh"] = quarters[newest]
            await self._import_statistics(meter, quarters)
        st["backfilled"] = True
        st["since"] = since.isoformat()
        cutoff = (dt_util.now().date() - timedelta(days=KEEP_DAYS)).isoformat()
        st["days"] = {d: v for d, v in st["days"].items() if d >= cutoff}

        # sensor values
        meter.last_end = datetime.fromisoformat(st["last_end"]) if st.get("last_end") else None
        meter.last_kwh = st.get("last_kwh")
        today = dt_util.now().date()
        y = st["days"].get((today - timedelta(days=1)).isoformat())
        meter.yesterday_kwh, meter.yesterday_quarters = (y[0], y[1]) if y else (None, 0)
        month = today.strftime("%Y-%m")
        meter.month_kwh = round(sum(v[0] for d, v in st["days"].items() if d.startswith(month)), 3)
        meter.peaks = dict(sorted(st["peaks"].items()))
        self._meter_reading(meter, st, readings)

    def _meter_reading(self, meter: MeterData, st: dict, readings: list[dict]) -> None:
        """Real reading if the portal has one, else calibration + consumption since. Never decreases."""
        real = P.parse_meter_readings(readings)
        value, source = None, None
        if real:
            value, source = real[-1][1], "meter"
        else:
            reading = self.config_entry.options.get(CONF_CALIBRATION_READING)
            cal_date = self.config_entry.options.get(CONF_CALIBRATION_DATE)
            if reading is not None and cal_date:
                value = float(reading) + sum(v[0] for d, v in st["days"].items() if d > str(cal_date))
                source = f"calibrated ({reading} kWh at end of {cal_date})"
        if value is not None:
            value = round(max(value, st.get("last_meter", 0.0)), 3)
            st["last_meter"] = value
        meter.meter_reading, meter.meter_reading_source = value, source

    async def _import_statistics(self, meter: MeterData, quarters: dict[datetime, float]) -> None:
        """Hourly consumption (running sum, continued from the last row before the window) and
        hourly 15-min power (min/mean/max) as external statistics."""
        mpid = meter.meter_point_id
        hours = P.hourly(quarters)
        first_hour = min(hours)
        cons_id = consumption_statistic_id(mpid)

        def _anchor() -> float:
            for lookback in (timedelta(days=7), timedelta(days=800)):
                rows = statistics_during_period(
                    self.hass, first_hour - lookback, first_hour, {cons_id}, "hour", None, {"sum"}
                ).get(cons_id)
                if rows:
                    return float(rows[-1]["sum"] or 0.0)
            return 0.0

        running = await get_instance(self.hass).async_add_executor_job(_anchor)
        cons_rows: list[StatisticData] = []
        peak_rows: list[StatisticData] = []
        for hour, s in hours.items():
            running += s.kwh
            cons_rows.append(StatisticData(start=hour, state=s.kwh, sum=round(running, 6)))
            peak_rows.append(StatisticData(start=hour, mean=s.kw_mean, min=s.kw_min, max=s.kw_max))

        async_add_external_statistics(self.hass, StatisticMetaData(
            mean_type=StatisticMeanType.NONE, has_sum=True, name=f"{meter.short_name} Consumption",
            source=DOMAIN, statistic_id=cons_id, unit_class="energy",
            unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ), cons_rows)
        async_add_external_statistics(self.hass, StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC, has_sum=False, name=f"{meter.short_name} 15-min peak power",
            source=DOMAIN, statistic_id=peak_statistic_id(mpid), unit_class="power",
            unit_of_measurement=UnitOfPower.KILO_WATT,
        ), peak_rows)
        _LOGGER.info("meter %s: imported %s hours (%s → %s), running total %.3f kWh",
                     mpid, len(cons_rows), first_hour, max(hours), running)
