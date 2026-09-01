"""Birdwatch sensors."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfPower,
    UnitOfSignalStrength,
    UnitOfTemperature,
)
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirdwatchConfigEntry
from .entity import BirdwatchEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class BirdwatchSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict], Any]


SENSORS = (
    BirdwatchSensorDescription(key="battery", translation_key="battery", native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("battery_percent")),
    BirdwatchSensorDescription(key="battery_voltage", translation_key="battery_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT, device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda d: d.get("battery_voltage")),
    BirdwatchSensorDescription(key="battery_current", translation_key="battery_current",
        native_unit_of_measurement=UnitOfElectricCurrent.MILLIAMPERE, device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda d: d.get("battery_current_ma")),
    BirdwatchSensorDescription(key="battery_power", translation_key="battery_power",
        native_unit_of_measurement=UnitOfPower.MILLIWATT, device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda d: d.get("battery_power_mw")),
    BirdwatchSensorDescription(key="charge_state", translation_key="charge_state",
        value_fn=lambda d: d.get("charge_state")),
    BirdwatchSensorDescription(key="wifi_signal", translation_key="wifi_signal",
        native_unit_of_measurement=UnitOfSignalStrength.DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH, state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda d: d.get("rssi")),
    BirdwatchSensorDescription(key="esp_temperature", translation_key="esp_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS, device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.get("esp_temp_c")),
    BirdwatchSensorDescription(key="power_mode", translation_key="power_mode",
        value_fn=lambda d: d.get("power_mode")),
    BirdwatchSensorDescription(key="last_seen", translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.get("last_seen")),
    BirdwatchSensorDescription(key="firmware", translation_key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda d: d.get("firmware_version")),
    BirdwatchSensorDescription(key="wake_reason", translation_key="wake_reason",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda d: d.get("wake_reason")),
    BirdwatchSensorDescription(key="visits_today", translation_key="visits_today",
        state_class=SensorStateClass.TOTAL, value_fn=lambda d: d.get("today", {}).get("visits")),
    BirdwatchSensorDescription(key="photos_today", translation_key="photos_today",
        state_class=SensorStateClass.TOTAL, value_fn=lambda d: d.get("today", {}).get("photos")),
    BirdwatchSensorDescription(key="bird_photos_today", translation_key="bird_photos_today",
        state_class=SensorStateClass.TOTAL, value_fn=lambda d: d.get("today", {}).get("bird_photos")),
    BirdwatchSensorDescription(key="species_today", translation_key="species_today",
        state_class=SensorStateClass.TOTAL, value_fn=lambda d: d.get("today", {}).get("species")),
    BirdwatchSensorDescription(key="last_species", translation_key="last_species",
        value_fn=lambda d: (d.get("last_bird") or {}).get("species")),
    BirdwatchSensorDescription(key="last_confidence", translation_key="last_confidence",
        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: round((d.get("last_bird") or {}).get("confidence", 0) * 100, 1)
        if (d.get("last_bird") or {}).get("confidence") is not None else None),
    BirdwatchSensorDescription(key="last_bird_seen", translation_key="last_bird_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: (d.get("last_bird") or {}).get("timestamp")),
)


class BirdwatchSensor(BirdwatchEntity, SensorEntity):
    entity_description: BirdwatchSensorDescription

    def __init__(self, coordinator, device_id, description):
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def native_value(self):
        value = self.entity_description.value_fn(self.device)
        if self.entity_description.device_class == SensorDeviceClass.TIMESTAMP and isinstance(value, str):
            from datetime import datetime
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return None
        return value


async def async_setup_entry(entry: BirdwatchConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    def add_new_devices() -> None:
        new = [device_id for device_id in coordinator.devices if device_id not in known]
        if not new:
            return
        known.update(new)
        async_add_entities(
            BirdwatchSensor(coordinator, device_id, description)
            for device_id in new
            for description in SENSORS
        )

    add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_new_devices))
