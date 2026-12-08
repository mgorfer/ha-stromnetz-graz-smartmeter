"""Config flow for Stromnetz Graz."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SNGrazApi, SNGrazAuthError, SNGrazError
from .const import CONF_CALIBRATION_DATE, CONF_CALIBRATION_READING, DOMAIN


async def _validate(hass, username: str, password: str) -> str | None:
    try:
        await SNGrazApi(async_get_clientsession(hass), username, password).login()
    except SNGrazAuthError:
        return "invalid_auth"
    except (SNGrazError, aiohttp.ClientError, TimeoutError):
        return "cannot_connect"
    return None


class SNGrazConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_USERNAME].lower())
            self._abort_if_unique_id_configured()
            if not (error := await _validate(self.hass, user_input[CONF_USERNAME], user_input[CONF_PASSWORD])):
                return self.async_create_entry(title=user_input[CONF_USERNAME], data=user_input)
            errors["base"] = error
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_USERNAME): str,
            vol.Required(CONF_PASSWORD): selector.TextSelector(selector.TextSelectorConfig(type="password")),
        }))

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (error := await _validate(self.hass, entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])):
                return self.async_update_reload_and_abort(entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]})
            errors["base"] = error
        return self.async_show_form(step_id="reauth_confirm", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_PASSWORD): selector.TextSelector(selector.TextSelectorConfig(type="password")),
        }))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SNGrazOptionsFlow()


class SNGrazOptionsFlow(OptionsFlow):
    """Calibrate the meter reading (needed while the portal has no valid absolute readings)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional(CONF_CALIBRATION_READING, description={"suggested_value": opts.get(CONF_CALIBRATION_READING)}):
                selector.NumberSelector(selector.NumberSelectorConfig(min=0, step=0.01, mode="box", unit_of_measurement="kWh")),
            vol.Optional(CONF_CALIBRATION_DATE, description={"suggested_value": opts.get(CONF_CALIBRATION_DATE)}):
                selector.DateSelector(),
        }))
