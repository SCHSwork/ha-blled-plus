"""Keeps the controller's status in Home Assistant up to date.

The controller pushes its status over a live connection (the same one its status page uses), so
changes show up straight away. A slow poll runs as well, to notice the controller going away.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BlledApi, BlledAuthError, BlledError
from .const import DOMAIN, STATUS_POLL_SECONDS, UPDATE_CHECK_MINUTES

_LOGGER = logging.getLogger(__name__)

# Lite controllers don't have the error descriptions built in; their own status page reads them
# from the project on GitHub, and so do we.
DESCRIPTIONS_URL = "https://raw.githubusercontent.com/SCHSwork/BLLED-Plus/main/docs/hms_en.json"


class BlledCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Status of one controller."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: BlledApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {api.host}",
            update_interval=timedelta(seconds=STATUS_POLL_SECONDS),
        )
        self.api = api
        self.update_info: dict[str, Any] = {}
        self._update_checked: float | None = None
        self._descriptions: dict[str, Any] | None = None
        self._descriptions_tried: float | None = None
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self.last_brightness = 100  # what "on" goes back to after "off"
        self.descriptions_url = DESCRIPTIONS_URL

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            status = await self.api.status()
        except BlledAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except BlledError as err:
            raise UpdateFailed(str(err)) from err
        self._note(status)
        return status

    def _note(self, status: dict[str, Any]) -> None:
        b = status.get("brightness")
        if isinstance(b, (int, float)) and b > 0:
            self.last_brightness = int(b)

    async def _live(self, status: dict[str, Any]) -> None:
        self._note(status)
        self.async_set_updated_data(status)

    async def async_start(self) -> None:
        """Start the live connection and the update checks (after the first refresh)."""
        self._stop.clear()
        self._tasks.append(self.config_entry.async_create_background_task(
            self.hass, self.api.listen(self._live, self._stop), f"{DOMAIN} live {self.api.host}"))
        self._tasks.append(self.config_entry.async_create_background_task(
            self.hass, self._update_loop(), f"{DOMAIN} updates {self.api.host}"))

    async def async_stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()

    # --- firmware updates -------------------------------------------------------------------

    async def refresh_update_info(self) -> None:
        try:
            self.update_info = await self.api.update_state()
        except BlledError as err:
            _LOGGER.debug("Update state from %s: %s", self.api.host, err)
            return
        self.async_update_listeners()

    async def _update_loop(self) -> None:
        while not self._stop.is_set():
            await self.refresh_update_info()
            info = self.update_info
            due = self._update_checked is None or time.monotonic() - self._update_checked > UPDATE_CHECK_MINUTES * 60
            checked_ago = info.get("checkedAgo", -1)
            if due and not info.get("busy") and (checked_ago < 0 or checked_ago > UPDATE_CHECK_MINUTES * 60):
                # Ask the controller to look on GitHub (it pauses its printer connection briefly)
                self._update_checked = time.monotonic()
                try:
                    await self.api.start_update("check")
                except BlledError as err:
                    _LOGGER.debug("Update check on %s: %s", self.api.host, err)
            elif due:
                self._update_checked = time.monotonic()
            wait = 2 if info.get("busy") else 300
            try:
                await asyncio.wait_for(self._stop.wait(), wait)
            except asyncio.TimeoutError:
                pass

    # --- what error codes mean --------------------------------------------------------------

    async def error_description(self, kind: str, code: str) -> str | None:
        """kind 'h' (HMS code like 0300_0200_0001_0001) or 'e' (print error like 0300_800C)."""
        if self._descriptions is None and (self._descriptions_tried is None or time.monotonic() - self._descriptions_tried > 3600):
            self._descriptions_tried = time.monotonic()
            table = await self.api.error_descriptions()
            if table is None:
                try:
                    session = async_get_clientsession(self.hass)
                    async with session.get(self.descriptions_url, timeout=aiohttp.ClientTimeout(total=20)) as r:
                        if r.status == 200:
                            table = await r.json(content_type=None)
                except Exception as err:  # noqa: BLE001 - no internet, GitHub down...: just no descriptions
                    _LOGGER.debug("Error descriptions from GitHub: %s", err)
            self._descriptions = table
        if not self._descriptions:
            return None
        entry = self._descriptions.get(kind, {}).get(code.replace("_", "").upper())
        if entry is None:
            return None
        if isinstance(entry, str):
            return entry
        # Different wording per printer: the H2 one on H2 printers, else the general one
        h2 = bool((self.data or {}).get("h2"))
        pick = next((t for t, m in entry if h2 and "H2" in m), None) or next((t for t, m in entry if not m), None)
        return pick or entry[0][0]
