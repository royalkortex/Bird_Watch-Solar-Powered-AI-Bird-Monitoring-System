"""Birdwatch update coordinator."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BirdwatchApi, BirdwatchApiError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, LOGGER


class BirdwatchCoordinator(DataUpdateCoordinator[dict]):
    """Fetch all Birdwatch data in one request."""

    def __init__(self, hass: HomeAssistant, api: BirdwatchApi) -> None:
        super().__init__(
            hass,
            logger=LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.api = api

    async def _async_update_data(self) -> dict:
        try:
            return await self.api.overview()
        except BirdwatchApiError as err:
            raise UpdateFailed(str(err)) from err

    @property
    def devices(self) -> dict[str, dict]:
        return {d["device_id"]: d for d in self.data.get("devices", [])} if self.data else {}
