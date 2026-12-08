"""BLLED Plus: the LED controller for Bambu Lab printers, in Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BlledApi
from .coordinator import BlledCoordinator
from .panel import async_entry_unloaded, async_setup_panel, async_show_panel

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.LIGHT, Platform.SENSOR, Platform.SWITCH, Platform.UPDATE]

type BlledConfigEntry = ConfigEntry[BlledCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: BlledConfigEntry) -> bool:
    api = BlledApi(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data.get(CONF_USERNAME, ""),
        entry.data.get(CONF_PASSWORD, ""),
    )
    coordinator = BlledCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_start()
    # The controller's own pages, in a sidebar tab for administrators
    await async_setup_panel(hass)
    await async_show_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BlledConfigEntry) -> bool:
    await entry.runtime_data.async_stop()
    async_entry_unloaded(hass, entry.entry_id)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
