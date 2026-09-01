"""Birdwatch binary sensors."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirdwatchConfigEntry
from .entity import BirdwatchEntity

PARALLEL_UPDATES = 0


class BirdwatchBinarySensor(BirdwatchEntity, BinarySensorEntity):
    def __init__(self, coordinator, device_id: str, key: str) -> None:
        super().__init__(coordinator, device_id)
        self.key = key
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_translation_key = key
        if key == "online":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return bool(self.device.get("online" if self.key == "online" else "survival_mode"))


async def async_setup_entry(entry: BirdwatchConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    def add_new_devices() -> None:
        new = [device_id for device_id in coordinator.devices if device_id not in known]
        if not new:
            return
        known.update(new)
        async_add_entities(
            BirdwatchBinarySensor(coordinator, device_id, key)
            for device_id in new
            for key in ("online", "survival_mode")
        )

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))
