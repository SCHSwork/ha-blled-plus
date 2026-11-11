"""Buttons: dismiss the printer error, wake the lights, restart, reconnect to the printer."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .api import BlledError
from .const import STATUS_TO_MODE
from .coordinator import BlledCoordinator
from .entity import BlledEntity


@dataclass(frozen=True, kw_only=True)
class BlledButtonDescription(ButtonEntityDescription):
    press: Callable[[BlledCoordinator], Awaitable[None]]
    available: Callable[[dict], bool] = lambda s: True


async def _wake(c: BlledCoordinator) -> None:
    # Setting the mode it's already in restarts the idle timer (and turns it back on if it went idle)
    await c.api.set_strip(mode=STATUS_TO_MODE.get((c.data or {}).get("mode", ""), "auto"))


BUTTONS = (
    BlledButtonDescription(
        key="dismiss_error",
        translation_key="dismiss_error",
        press=lambda c: c.api.dismiss_error(),
        # Full edition, and only while there is an error on the lights
        available=lambda s: bool(s.get("canDismiss")) and bool(s.get("hms")),
    ),
    BlledButtonDescription(key="wake", translation_key="wake", press=_wake),
    BlledButtonDescription(
        key="reconnect", translation_key="reconnect", entity_category=EntityCategory.CONFIG, press=lambda c: c.api.reconnect_printer()
    ),
    BlledButtonDescription(
        key="restart",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        press=lambda c: c.api.restart(),
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(BlledButton(entry.runtime_data, d) for d in BUTTONS)


class BlledButton(BlledEntity, ButtonEntity):
    entity_description: BlledButtonDescription

    def __init__(self, coordinator: BlledCoordinator, description: BlledButtonDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.entity_description.available(self.status)

    async def async_press(self) -> None:
        try:
            await self.entity_description.press(self.coordinator)
        except BlledError as err:
            raise HomeAssistantError(str(err)) from err
        if self.entity_description.key != "restart":
            await self.coordinator.async_request_refresh()
