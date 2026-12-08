"""Stromnetz Graz smart-meter integration (lean rewrite, 2026-12).

Replaces dreautall/ha-stromnetzgraz 0.1.14 under the same domain so entity ids, the device and the
long-term statistics continue. Differences: no pandas/numpy/pyJWT/stromnetzgraz dependencies, HA's
shared aiohttp session, polls every 6 h and only fetches new data (+3 days overlap for corrections),
works without valid absolute meter readings (calibration via options), and adds 15-min peak power.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SNGrazApi
from .coordinator import SNGrazCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _migrate_device_identifiers(hass, entry)
    api = SNGrazApi(async_get_clientsession(hass), entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    coordinator = SNGrazCoordinator(hass, entry, api)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _migrate_device_identifiers(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The previous integration registered the meter device with an int identifier; use str."""
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if any(not isinstance(value, str) for _, value in device.identifiers):
            registry.async_update_device(
                device.id, new_identifiers={(domain, str(value)) for domain, value in device.identifiers}
            )
