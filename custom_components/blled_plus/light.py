"""The LED strip as a light: on/off, brightness, and the controller's modes as effects."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_EFFECT, ColorMode, LightEntity, LightEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .api import BlledError
from .const import MODES, STATUS_TO_MODE
from .entity import BlledEntity

EFFECT_TO_MODE = {v: k for k, v in MODES.items()}


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([BlledStrip(entry.runtime_data)])


class BlledStrip(BlledEntity, LightEntity):
    """The strip. Off = brightness 0 on the controller; on goes back to the last brightness."""

    _attr_name = None  # the device's main entity: named after the device
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = list(MODES.values())
    _attr_translation_key = "strip"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "strip")

    @property
    def is_on(self) -> bool:
        return (self.status.get("brightness") or 0) > 0

    @property
    def brightness(self) -> int | None:
        b = self.status.get("brightness")
        return None if b is None else round(b * 255 / 100)

    @property
    def effect(self) -> str | None:
        mode = STATUS_TO_MODE.get(self.status.get("mode", ""))
        return MODES.get(mode) if mode else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self.status
        return {
            "showing_color": s.get("ledRGB"),
            "showing_effect": s.get("ledFx"),
            "quiet_hours": s.get("quietActive"),
            "idle_off": s.get("mode") == "idle-off",
        }

    async def _set(self, **kw) -> None:
        try:
            await self.coordinator.api.set_strip(**kw)
        except BlledError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        kw: dict[str, Any] = {}
        if ATTR_BRIGHTNESS in kwargs:
            kw["brightness"] = max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
        elif not self.is_on:
            kw["brightness"] = self.coordinator.last_brightness or 100
        if ATTR_EFFECT in kwargs and kwargs[ATTR_EFFECT] in EFFECT_TO_MODE:
            kw["mode"] = EFFECT_TO_MODE[kwargs[ATTR_EFFECT]]
        if kw:
            await self._set(**kw)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(brightness=0)
