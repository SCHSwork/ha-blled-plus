"""Firmware updates in Home Assistant's own Updates list, installed by the controller from GitHub."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BlledConfigEntry
from .api import BlledError
from .coordinator import BlledCoordinator
from .entity import BlledEntity

RELEASES = "https://github.com/SCHSwork/BLLED-Plus/releases"


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([BlledFirmware(entry.runtime_data)])


class BlledFirmware(BlledEntity, UpdateEntity):
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    _attr_title = "BLLED Plus firmware"
    _attr_translation_key = "firmware"

    def __init__(self, coordinator: BlledCoordinator) -> None:
        super().__init__(coordinator, "firmware")

    @property
    def _info(self) -> dict[str, Any]:
        return self.coordinator.update_info

    @property
    def installed_version(self) -> str | None:
        return self.status.get("fw") or self._info.get("running")

    @property
    def latest_version(self) -> str | None:
        latest = (self._info.get("latest") or "").lstrip("v")
        if latest and self._info.get("newer"):
            return latest
        return self.installed_version  # up to date (or not checked yet)

    @property
    def release_url(self) -> str | None:
        latest = self._info.get("latest")
        return f"{RELEASES}/tag/{latest}" if latest else RELEASES

    @property
    def in_progress(self) -> bool:
        return bool(self._info.get("busy")) and self._info.get("state") in ("downloading", "installed")

    @property
    def update_percentage(self) -> int | None:
        total = self._info.get("total") or 0
        if self.in_progress and total:
            return min(100, round(100 * (self._info.get("bytes") or 0) / total))
        return None

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        try:
            await self.coordinator.api.start_update("install")
        except BlledError as err:
            raise HomeAssistantError(f"The controller couldn't start the update: {err}") from err
        # The controller downloads, checks the signature, installs and restarts by itself; follow along
        for _ in range(240):
            await asyncio.sleep(2)
            await self.coordinator.refresh_update_info()
            info = self._info
            if not info:
                continue  # restarting
            if info.get("state") == "failed" and not info.get("busy"):
                raise HomeAssistantError(f"The update failed: {info.get('error') or 'unknown error'}")
            if not info.get("newer") and not info.get("busy"):
                break
        await self.coordinator.async_request_refresh()
