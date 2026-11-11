"""Binary sensors: printer connected, door open, printer problem."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .coordinator import BlledCoordinator
from .entity import BlledEntity


@dataclass(frozen=True, kw_only=True)
class BlledBinaryDescription(BinarySensorEntityDescription):
    value: Callable[[dict], bool | None]


BINARY = (
    BlledBinaryDescription(
        key="printer_connected",
        translation_key="printer_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: bool(s.get("printerConnection")),
    ),
    BlledBinaryDescription(
        key="door",
        device_class=BinarySensorDeviceClass.DOOR,
        value=lambda s: bool(s.get("doorOpen")) if s.get("printerConnection") else None,
    ),
    BlledBinaryDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda s: bool(s.get("hms")),
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(BlledBinary(entry.runtime_data, d) for d in BINARY)


class BlledBinary(BlledEntity, BinarySensorEntity):
    entity_description: BlledBinaryDescription

    def __init__(self, coordinator: BlledCoordinator, description: BlledBinaryDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value(self.status)
