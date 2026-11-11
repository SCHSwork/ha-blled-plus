"""Shared base for BLLED Plus entities."""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo, format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BAMBU_DOMAIN, DOMAIN, MANUFACTURER
from .coordinator import BlledCoordinator


class BlledEntity(CoordinatorEntity[BlledCoordinator]):
    """Belongs to the controller's device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BlledCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        status = coordinator.data or {}
        mac = format_mac(status.get("mac", coordinator.config_entry.unique_id or coordinator.api.host))
        self._attr_unique_id = f"{mac}_{key}"
        info = DeviceInfo(
            identifiers={(DOMAIN, mac)},
            connections={(dr.CONNECTION_NETWORK_MAC, mac)},
            manufacturer=MANUFACTURER,
            model=f"BLLED controller ({status.get('edition', 'full')} edition)",
            name=f"BLLED Plus {status.get('host') or ''}".strip(),
            sw_version=status.get("fw"),
            configuration_url=coordinator.api.base,
        )
        # Show it next to its printer when the Bambu Lab integration has that printer
        serial = status.get("serial")
        if serial:
            reg = dr.async_get(coordinator.hass)
            if reg.async_get_device(identifiers={(BAMBU_DOMAIN, serial)}):
                info["via_device"] = (BAMBU_DOMAIN, serial)
        self._attr_device_info = info

    @property
    def status(self) -> dict:
        return self.coordinator.data or {}
