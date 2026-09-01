"""Config flow for Birdwatch."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BirdwatchApi, BirdwatchApiError, BirdwatchAuthError
from .const import CONF_API_KEY, DOMAIN


class BirdwatchConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure Birdwatch."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_URL].strip().rstrip("/")
            api_key = user_input[CONF_API_KEY].strip()
            try:
                data = await BirdwatchApi(
                    async_get_clientsession(self.hass), url, api_key
                ).overview()
            except BirdwatchAuthError:
                errors["base"] = "invalid_auth"
            except BirdwatchApiError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id("birdwatch_server")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Birdwatch",
                    data={CONF_URL: url, CONF_API_KEY: api_key},
                )

        schema = vol.Schema({
            vol.Required(CONF_URL, default=(user_input or {}).get(CONF_URL, "http://")): str,
            vol.Required(CONF_API_KEY, default=(user_input or {}).get(CONF_API_KEY, "")): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
