"""Sensors for the Stromnetz Graz integration."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import MeterData, SNGrazCoordinator


def _peak(m: MeterData, key: str) -> dict | None:
    return m.peaks.get(key)


def _month_key() -> str:
    return dt_util.now().strftime("%Y-%m")


def _year_peak(m: MeterData) -> dict | None:
    year = dt_util.now().strftime("%Y")
    peaks = [p for k, p in m.peaks.items() if k.startswith(year)]
    return max(peaks, key=lambda p: p["kw"]) if peaks else None


def _peak_attrs(p: dict | None) -> dict[str, Any]:
    return {"interval_start": p["start"], "interval_end": p["end"]} if p else {}


@dataclass(frozen=True, kw_only=True)
class SNGrazSensorDescription(SensorEntityDescription):
    value: Callable[[MeterData], Any]
    attrs: Callable[[MeterData], dict[str, Any]] = lambda m: {}
    legacy_unique_key: str | None = None  # keeps entity ids of the previous integration


SENSORS: tuple[SNGrazSensorDescription, ...] = (
    SNGrazSensorDescription(
        key="meter_reading", legacy_unique_key="lastMeterReading", name="Meter reading",
        icon="mdi:meter-electric", device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value=lambda m: m.meter_reading, attrs=lambda m: {"source": m.meter_reading_source},
    ),
    SNGrazSensorDescription(
        key="last_quarter_consumption", legacy_unique_key="lastMeterConsumption", name="Latest 15-min consumption",
        icon="mdi:lightning-bolt-circle", native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value=lambda m: m.last_kwh, attrs=lambda m: {"interval_end": m.last_end.isoformat() if m.last_end else None},
    ),
    SNGrazSensorDescription(
        key="consumption_yesterday", name="Consumption yesterday", icon="mdi:calendar-today",
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda m: m.yesterday_kwh,
        attrs=lambda m: {"quarters": m.yesterday_quarters, "complete": m.yesterday_quarters >= 92},
    ),
    SNGrazSensorDescription(
        key="consumption_this_month", name="Consumption this month", icon="mdi:calendar-month",
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda m: m.month_kwh,
    ),
    SNGrazSensorDescription(
        key="peak_this_month", name="Peak 15-min power this month", icon="mdi:summit",
        device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value=lambda m: (_peak(m, _month_key()) or {}).get("kw"),
        attrs=lambda m: _peak_attrs(_peak(m, _month_key())),
    ),
    SNGrazSensorDescription(
        key="peak_this_year", name="Peak 15-min power this year", icon="mdi:summit",
        device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value=lambda m: (_year_peak(m) or {}).get("kw"),
        attrs=lambda m: {**_peak_attrs(_year_peak(m)), "monthly_peaks": {k: p["kw"] for k, p in m.peaks.items()}},
    ),
    SNGrazSensorDescription(
        key="data_until", name="Data available until", icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda m: m.last_end,
    ),
    SNGrazSensorDescription(
        key="opt_state", name="Smart meter data level", icon="mdi:tune-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda m: m.opt_state,
        attrs=lambda m: {"OptIn": "15-min values", "OptMiddle": "daily values", "OptOut": "no data"},
    ),
    SNGrazSensorDescription(
        key="customer_interface", name="Smart meter customer interface", icon="mdi:serial-port",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda m: m.customer_interface,
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator: SNGrazCoordinator = entry.runtime_data
    several = len(coordinator.data) > 1
    async_add_entities(
        SNGrazSensor(coordinator, mpid, desc, several) for mpid in coordinator.data for desc in SENSORS
    )


class SNGrazSensor(CoordinatorEntity[SNGrazCoordinator], SensorEntity):
    entity_description: SNGrazSensorDescription
    _attr_has_entity_name = True

    def __init__(self, coordinator: SNGrazCoordinator, mpid: int, desc: SNGrazSensorDescription, several: bool) -> None:
        super().__init__(coordinator)
        self.entity_description = desc
        self._mpid = mpid
        m = coordinator.data[mpid]
        key = desc.legacy_unique_key or desc.key
        self._attr_unique_id = f"{m.customer_id}_{mpid}_{key}"
        self._attr_name = desc.name
        # readable default entity ids for new sensors (registry keeps existing ones)
        self.entity_id = f"sensor.stromnetz_graz_{desc.key}" + (f"_{mpid}" if several else "")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(mpid))},
            name="Stromnetz Graz" + (f" {m.short_name}" if several else ""),
            manufacturer="Stromnetz Graz", model="Smart meter", serial_number=m.short_name,
            configuration_url="https://webportal.stromnetz-graz.at/",
        )

    @property
    def _meter(self) -> MeterData | None:
        return self.coordinator.data.get(self._mpid)

    @property
    def available(self) -> bool:
        return super().available and self._meter is not None

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self._meter) if self._meter else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs(self._meter) if self._meter else {}
