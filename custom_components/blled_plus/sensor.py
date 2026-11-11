"""Sensors: the printer error (with what it means), what the strip shows, Wi-Fi, last restart."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .coordinator import BlledCoordinator
from .entity import BlledEntity


@dataclass(frozen=True, kw_only=True)
class BlledSensorDescription(SensorEntityDescription):
    value: Callable[[dict], Any]


def _showing(s: dict) -> str | None:
    mode = s.get("mode")
    if mode == "idle-off":
        return "Off (idle)"
    if s.get("workLight"):
        return "Work light (door open)"
    rgb, fx = s.get("ledRGB"), s.get("ledFx")
    if not rgb:
        return None
    dark = rgb.lower() in ("#000000", "000000") and not s.get("ledWW") and not s.get("ledCW")
    if dark:
        return "Off"
    return f"{rgb} {fx}" if fx and fx != "solid" else rgb


SENSORS = (
    BlledSensorDescription(key="showing", translation_key="showing", value=_showing),
    BlledSensorDescription(
        key="printer_state", translation_key="printer_state", value=lambda s: (s.get("gcodeState") or None) if s.get("printerConnection") else None
    ),
    BlledSensorDescription(
        key="progress",
        translation_key="progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s: s.get("percent") if s.get("printerConnection") else None,
    ),
    BlledSensorDescription(
        key="chamber_temp",
        translation_key="chamber_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,  # the Bambu Lab integration has the printer's own
        value=lambda s: s.get("chamberTemp") if s.get("printerConnection") and s.get("chamberTemp") else None,
    ),
    BlledSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: s.get("wifi_rssi"),
    ),
    BlledSensorDescription(
        key="last_restart", translation_key="last_restart", entity_category=EntityCategory.DIAGNOSTIC, value=lambda s: s.get("restartWhy") or None
    ),
    BlledSensorDescription(
        key="free_memory",
        translation_key="free_memory",
        native_unit_of_measurement="kB",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda s: round(s["heap"] / 1024) if isinstance(s.get("heap"), (int, float)) else None,
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([*(BlledSensor(c, d) for d in SENSORS), BlledErrorSensor(c)])


class BlledSensor(BlledEntity, SensorEntity):
    entity_description: BlledSensorDescription

    def __init__(self, coordinator: BlledCoordinator, description: BlledSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.status)


class BlledErrorSensor(BlledEntity, SensorEntity):
    """The printer's current problem: its code, with what it means as an attribute."""

    _attr_translation_key = "printer_error"

    def __init__(self, coordinator: BlledCoordinator) -> None:
        super().__init__(coordinator, "printer_error")
        self._described: tuple[str, str] | None = None
        self._description: str | None = None

    def _current(self) -> tuple[str, str] | None:
        s = self.status
        if s.get("hms") and s.get("hmsCode"):
            return ("h", s["hmsCode"])
        if s.get("printError") and s.get("gcodeState") in ("FAILED", "PAUSE"):
            return ("e", s["printError"])
        return None

    @property
    def native_value(self) -> str:
        cur = self._current()
        if cur is None:
            return "None"
        return ("HMS_" if cur[0] == "h" else "") + cur[1]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cur = self._current()
        return {
            "severity": self.status.get("hms") or None,
            "description": self._description if cur == self._described else None,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        cur = self._current()
        if cur and cur != self._described:
            self.hass.async_create_task(self._describe(cur))
        super()._handle_coordinator_update()

    async def _describe(self, cur: tuple[str, str]) -> None:
        self._description = await self.coordinator.error_description(*cur)
        self._described = cur
        self.async_write_ha_state()
