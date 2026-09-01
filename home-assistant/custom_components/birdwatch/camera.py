"""Latest Birdwatch photo camera entities."""
from __future__ import annotations

from homeassistant.components.camera import Camera
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirdwatchConfigEntry
from .entity import BirdwatchEntity

PARALLEL_UPDATES = 0


class BirdwatchCamera(BirdwatchEntity, Camera):
    _attr_translation_key = "latest_photo"

    def __init__(self, coordinator, device_id: str) -> None:
        BirdwatchEntity.__init__(self, coordinator, device_id)
        Camera.__init__(self)
        self._attr_unique_id = f"{device_id}_latest_photo"

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        image, _content_type = await self.coordinator.api.image(self.device_id)
        return image

    @property
    def extra_state_attributes(self):
        bird = self.device.get("last_bird") or {}
        return {
            "species": bird.get("species"),
            "confidence": bird.get("confidence"),
            "captured_at": bird.get("timestamp"),
        }


async def async_setup_entry(entry: BirdwatchConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    def add_new_devices() -> None:
        new = [device_id for device_id in coordinator.devices if device_id not in known]
        if not new:
            return
        known.update(new)
        async_add_entities(BirdwatchCamera(coordinator, device_id) for device_id in new)

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))
