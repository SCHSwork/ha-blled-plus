"""BLLED Plus in a real Home Assistant, against a fake controller."""

import asyncio
from ipaddress import ip_address

import pytest

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.blled_plus.const import DOMAIN

LIGHT = "light.blled_plus_blled"


async def add(hass: HomeAssistant, host: str, user: str = "", pw: str = ""):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_USERNAME: user, CONF_PASSWORD: pw}
    )
    await hass.async_block_till_done()
    return result


async def until(cond, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        if cond():
            return True
        await asyncio.sleep(0.05)
    return cond()


async def unload_all(hass):
    for e in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(e.entry_id)
    await hass.async_block_till_done()


async def test_add_by_address(hass: HomeAssistant, controller):
    result = await add(hass, controller.hostport)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "BLLED Plus (blled)"
    assert result["result"].unique_id == "aa:bb:cc:dd:ee:01"
    # The same controller again is refused
    again = await add(hass, controller.hostport)
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"
    await unload_all(hass)


async def test_wrong_address(hass: HomeAssistant, socket_enabled):
    result = await add(hass, "127.0.0.1:9")
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "cannot_connect"}


async def test_login(hass: HomeAssistant, controller_with_login):
    bad = await add(hass, controller_with_login.hostport, "lincoln", "nope")
    assert bad["type"] is FlowResultType.FORM and bad["errors"] == {"base": "invalid_auth"}
    good = await hass.config_entries.flow.async_configure(
        bad["flow_id"], {CONF_HOST: controller_with_login.hostport, CONF_USERNAME: "lincoln", CONF_PASSWORD: "secret"}
    )
    await hass.async_block_till_done()
    assert good["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(LIGHT).state == "on"  # it got in with the login
    await unload_all(hass)


async def test_old_firmware(hass: HomeAssistant, controller):
    del controller.status["mac"]
    result = await add(hass, controller.hostport)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "old_firmware"


async def test_found_on_network(hass: HomeAssistant, controller):
    info = ZeroconfServiceInfo(
        ip_address=ip_address("127.0.0.1"), ip_addresses=[ip_address("127.0.0.1")], port=controller.port,
        hostname="blled.local.", type="_blled._tcp.local.", name="blled._blled._tcp.local.", properties={},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == controller.hostport
    # Found again: no second prompt
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info)
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"
    await unload_all(hass)


async def test_strip(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    st = hass.states.get(LIGHT)
    assert st.state == "on"
    assert st.attributes["brightness"] == 204  # 80 %
    assert st.attributes["effect"] == "Follow printer"
    assert st.attributes["effect_list"] == ["Follow printer", "Work light", "Rainbow"]

    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    assert controller.status["brightness"] == 0
    assert await until(lambda: hass.states.get(LIGHT).state == "off")

    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT}, blocking=True)
    assert controller.status["brightness"] == 80  # back to where it was
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "brightness_pct": 50, "effect": "Rainbow"}, blocking=True)
    assert controller.status["brightness"] == 50 and controller.status["mode"] == "rgbcycle"
    assert await until(lambda: hass.states.get(LIGHT).attributes.get("effect") == "Rainbow")
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "effect": "Work light"}, blocking=True)
    assert controller.status["mode"] == "maintenance"
    assert controller.refused == 0  # every change carried the header
    await unload_all(hass)


async def test_live_updates(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    assert await until(lambda: len(controller.sockets) == 1), "the live connection opened"
    controller.status.update(doorOpen=True, gcodeState="RUNNING", percent=42)
    await controller.push()
    assert await until(lambda: hass.states.get("binary_sensor.blled_plus_blled_door").state == "on")
    assert hass.states.get("sensor.blled_plus_blled_print_progress").state == "42"
    assert hass.states.get("sensor.blled_plus_blled_printer_state").state == "RUNNING"
    await unload_all(hass)
    assert await until(lambda: len(controller.sockets) == 0), "the live connection closed on unload"


async def test_error_and_dismiss(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    btn = "button.blled_plus_blled_dismiss_error"
    assert hass.states.get(btn).state == "unavailable"  # nothing to dismiss
    assert hass.states.get("sensor.blled_plus_blled_printer_error").state == "None"
    controller.status.update(hms="Serious", hmsCode="0300_0200_0001_0001")
    await controller.push()
    assert await until(lambda: hass.states.get(btn).state != "unavailable")
    err = "sensor.blled_plus_blled_printer_error"
    assert hass.states.get(err).state == "HMS_0300_0200_0001_0001"
    assert await until(lambda: hass.states.get(err).attributes.get("description", "") and "nozzle temperature" in hass.states.get(err).attributes["description"])
    assert hass.states.get("binary_sensor.blled_plus_blled_printer_problem").state == "on"
    await hass.services.async_call("button", "press", {"entity_id": btn}, blocking=True)
    assert controller.dismissed == "0300_0200_0001_0001"
    assert await until(lambda: hass.states.get(err).state == "None")
    assert hass.states.get(btn).state == "unavailable"
    await unload_all(hass)


async def test_lite_has_no_dismiss_but_describes_errors(hass: HomeAssistant, lite_controller):
    await add(hass, lite_controller.hostport)
    hass.config_entries.async_entries(DOMAIN)[0].runtime_data.descriptions_url = f"http://{lite_controller.hostport}/github/hms_en.json"
    lite_controller.status.update(hms="Serious", hmsCode="0300_0200_0001_0001")
    await lite_controller.push()
    err = "sensor.blled_plus_blled_printer_error"
    assert await until(lambda: hass.states.get(err).state == "HMS_0300_0200_0001_0001")
    assert await until(lambda: (hass.states.get(err).attributes.get("description") or "").startswith("From GitHub"))
    assert hass.states.get("button.blled_plus_blled_dismiss_error").state == "unavailable"
    assert hass.states.get("switch.blled_plus_blled_error_alert") is None
    await unload_all(hass)


async def test_error_switch(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    sw = "switch.blled_plus_blled_error_alert"
    assert hass.states.get(sw).state == "off"  # no error, but still there for Apple Home
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    assert hass.states.get(sw).state == "off"  # can't make an error
    assert controller.dismissed is None
    controller.status.update(hms="Serious", hmsCode="0300_0200_0001_0001")
    await controller.push()
    assert await until(lambda: hass.states.get(sw).state == "on")
    await hass.services.async_call("switch", "turn_off", {"entity_id": sw}, blocking=True)
    assert controller.dismissed == "0300_0200_0001_0001"
    assert await until(lambda: hass.states.get(sw).state == "off")
    await unload_all(hass)


async def test_buttons(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    await hass.services.async_call("button", "press", {"entity_id": "button.blled_plus_blled_wake_lights"}, blocking=True)
    assert controller.posts[-1] == ("/api/quick", {"mode": "auto"})
    await hass.services.async_call("button", "press", {"entity_id": "button.blled_plus_blled_reconnect_to_printer"}, blocking=True)
    assert controller.posts[-1][0] == "/api/reconnect"
    await hass.services.async_call("button", "press", {"entity_id": "button.blled_plus_blled_restart"}, blocking=True)
    assert controller.posts[-1][0] == "/api/restart"
    await unload_all(hass)


async def test_firmware_update(hass: HomeAssistant, controller):
    controller.update.update(latest="v2.8.51", newer=True)
    await add(hass, controller.hostport)
    up = "update.blled_plus_blled_firmware"
    assert await until(lambda: hass.states.get(up) and hass.states.get(up).state == "on")
    assert hass.states.get(up).attributes["installed_version"] == "2.8.50"
    assert hass.states.get(up).attributes["latest_version"] == "2.8.51"
    await hass.services.async_call("update", "install", {"entity_id": up}, blocking=True)
    assert ("/api/github-update", {"do": "install"}) in controller.posts
    assert await until(lambda: hass.states.get(up).state == "off", 10)
    assert hass.states.get(up).attributes["installed_version"] == "2.8.51"
    await unload_all(hass)


async def test_controller_goes_away(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await controller.stop()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == "unavailable"
    await unload_all(hass)


async def test_device(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    dev = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "aa:bb:cc:dd:ee:01")})
    assert dev and dev.sw_version == "2.8.50" and dev.manufacturer == "BLLED Plus"
    ents = er.async_entries_for_device(er.async_get(hass), dev.id, include_disabled_entities=True)
    assert len(ents) >= 14
    await unload_all(hass)


async def test_login_changed_later(hass: HomeAssistant, controller):
    await add(hass, controller.hostport)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    controller.login = ("lincoln", "new")  # someone set a login on the controller
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows), "Home Assistant asks to sign in again"
    flow = next(f for f in flows if f["context"]["source"] == "reauth")
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {CONF_USERNAME: "lincoln", CONF_PASSWORD: "new"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"
    assert await until(lambda: hass.states.get(LIGHT).state == "on")
    await unload_all(hass)


async def test_lite_strip(hass: HomeAssistant, lite_controller):
    await add(hass, lite_controller.hostport)
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "brightness_pct": 30}, blocking=True)
    assert lite_controller.status["brightness"] == 30
    await unload_all(hass)
