"""Adding a BLLED Plus controller: found on the network, or by its address."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import BlledApi, BlledAuthError, BlledError
from .const import DOMAIN


class BlledConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow for BLLED Plus."""

    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._name = "BLLED Plus"

    async def _check(self, host: str, username: str = "", password: str = "") -> dict[str, Any]:
        api = BlledApi(async_get_clientsession(self.hass), host, username, password)
        return await api.status()

    async def _finish(self, status: dict[str, Any], data: dict[str, Any]) -> ConfigFlowResult:
        mac = status.get("mac")
        if not mac:
            return self.async_abort(reason="old_firmware")
        await self.async_set_unique_id(format_mac(mac))
        self._abort_if_unique_id_configured(updates={CONF_HOST: data[CONF_HOST]})
        host = status.get("host") or "BLLED Plus"
        return self.async_create_entry(title=f"BLLED Plus ({host})", data=data)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                status = await self._check(user_input[CONF_HOST], user_input.get(CONF_USERNAME, ""), user_input.get(CONF_PASSWORD, ""))
            except BlledAuthError:
                errors["base"] = "invalid_auth"
            except BlledError:
                errors["base"] = "cannot_connect"
            else:
                return await self._finish(status, user_input)
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, "blled.local")): str,
                vol.Optional(CONF_USERNAME, default=""): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        host = discovery_info.host
        if discovery_info.port and discovery_info.port != 80:
            host = f"{host}:{discovery_info.port}"
        try:
            status = await self._check(host)
        except BlledAuthError:
            status = None  # has a login: ask for it below
        except BlledError:
            return self.async_abort(reason="cannot_connect")
        if status is not None:
            if not status.get("mac"):
                return self.async_abort(reason="old_firmware")
            await self.async_set_unique_id(format_mac(status["mac"]))
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})
            self._name = f"BLLED Plus ({status.get('host') or discovery_info.hostname.split('.')[0]})"
        self._host = host
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._host
        if user_input is not None:
            data = {CONF_HOST: self._host, CONF_USERNAME: user_input.get(CONF_USERNAME, ""), CONF_PASSWORD: user_input.get(CONF_PASSWORD, "")}
            try:
                status = await self._check(self._host, data[CONF_USERNAME], data[CONF_PASSWORD])
            except BlledAuthError:
                errors["base"] = "invalid_auth"
            except BlledError:
                errors["base"] = "cannot_connect"
            else:
                return await self._finish(status, data)
        schema = vol.Schema({vol.Optional(CONF_USERNAME, default=""): str, vol.Optional(CONF_PASSWORD, default=""): str})
        return self.async_show_form(
            step_id="confirm", data_schema=schema, errors=errors, description_placeholders={"name": self._name, "host": self._host}
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            try:
                await self._check(entry.data[CONF_HOST], user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
            except BlledAuthError:
                errors["base"] = "invalid_auth"
            except BlledError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        schema = vol.Schema(
            {vol.Required(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")): str, vol.Required(CONF_PASSWORD): str}
        )
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors)
