"""Base Birdwatch entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BirdwatchCoordinator


class BirdwatchEntity(CoordinatorEntity[BirdwatchCoordinator]):
    """Base entity tied to one physical Birdwatch."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BirdwatchCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self.device_id = device_id
        device = coordinator.devices[device_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device.get("name") or device_id,
            manufacturer="Birdwatch",
            model="ESP32-CAM Birdwatch",
            sw_version=device.get("firmware_version"),
        )

    @property
    def device(self) -> dict:
        return self.coordinator.devices.get(self.device_id, {})

    @property
    def available(self) -> bool:
        return super().available and self.device_id in self.coordinator.devices
