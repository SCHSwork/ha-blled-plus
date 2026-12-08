"""The printer error as a switch: on while the lights show an error, turn it off to dismiss it.

A switch, unlike a button, is picked up by HomeKit Bridge (Apple Home) and other voice and
dashboard tools without extra setup, and it stays available when there's no error.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .api import BlledError
from .entity import BlledEntity


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    # Dismissing needs the full edition; lite controllers don't get a switch that can never work
    if (coordinator.data or {}).get("canDismiss"):
        async_add_entities([BlledErrorSwitch(coordinator)])


class BlledErrorSwitch(BlledEntity, SwitchEntity):
    _attr_translation_key = "error_alert"
    _attr_icon = "mdi:alert-octagon-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "error_alert")

    @property
    def available(self) -> bool:
        return super().available and bool(self.status.get("canDismiss"))

    @property
    def is_on(self) -> bool:
        return bool(self.status.get("hms"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        # Only the printer can raise an error: put the switch back to what's really showing
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self.is_on:
            return
        try:
            await self.coordinator.api.dismiss_error()
        except BlledError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()
