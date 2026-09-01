"""Birdwatch Home Assistant integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BirdwatchApi
from .const import CONF_API_KEY, PLATFORMS
from .coordinator import BirdwatchCoordinator

type BirdwatchConfigEntry = ConfigEntry[BirdwatchCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: BirdwatchConfigEntry) -> bool:
    """Set up Birdwatch from a config entry."""
    api = BirdwatchApi(
        async_get_clientsession(hass),
        entry.data["url"],
        entry.data[CONF_API_KEY],
    )
    coordinator = BirdwatchCoordinator(hass, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BirdwatchConfigEntry) -> bool:
    """Unload Birdwatch."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
