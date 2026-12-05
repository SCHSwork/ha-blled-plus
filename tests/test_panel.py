"""The sidebar tab: the controller's pages passed through Home Assistant, and who can get at them."""

import pytest

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant

from custom_components.blled_plus import panel
from custom_components.blled_plus.const import DOMAIN

from .test_blled_plus import add, unload_all


async def sessions(hass, hass_ws_client, token=None):
    ws = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "blled_plus/panel_sessions"})
    return await ws.receive_json()


async def link(hass, hass_ws_client) -> str:
    msg = await sessions(hass, hass_ws_client)
    assert msg["success"], msg
    (c,) = msg["result"]["controllers"]
    assert c["supported"] and c["url"].startswith("/api/blled_plus/ui/") and c["url"].endswith("/")
    return c["url"]


@pytest.fixture
async def setup(hass: HomeAssistant, controller):
    controller.status["fw"] = "2.8.53"
    await add(hass, controller.hostport)
    yield controller
    await unload_all(hass)


async def test_panel_in_sidebar_for_admins(hass: HomeAssistant, setup):
    p = hass.data[frontend.DATA_PANELS][panel.PANEL_PATH]
    assert p.require_admin
    assert p.config["_panel_custom"]["name"] == panel.PANEL_ELEMENT


async def test_only_admins_get_a_link(hass: HomeAssistant, setup, hass_ws_client, hass_read_only_access_token):
    msg = await sessions(hass, hass_ws_client, hass_read_only_access_token)
    assert not msg["success"] and msg["error"]["code"] == "unauthorized"


async def test_page_passes_through(hass: HomeAssistant, controller_with_login, hass_ws_client, hass_client_no_auth):
    c = controller_with_login
    c.status["fw"] = "2.8.53"
    await add(hass, c.hostport, "lincoln", "secret")
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    r = await client.get(url)  # Home Assistant adds the controller's login itself
    assert r.status == 200
    assert 'href="status"' in await r.text()
    assert "sandbox" in r.headers["Content-Security-Policy"]
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    assert "Set-Cookie" not in r.headers  # nothing from the controller lands on Home Assistant's address
    r = await client.get(url + "style.css")
    assert r.status == 200 and r.headers["Content-Type"].startswith("text/css")
    await unload_all(hass)


async def test_wrong_or_missing_key(hass: HomeAssistant, setup, hass_client_no_auth):
    client = await hass_client_no_auth()
    for path in ("/api/blled_plus/ui/nope/", "/api/blled_plus/ui/nope/api/status"):
        r = await client.get(path)
        assert r.status == 401
    assert setup.posts == []


async def test_browser_login_never_reaches_controller(hass: HomeAssistant, setup, hass_ws_client, hass_client):
    # Even Home Assistant's own login header stays in Home Assistant
    url = await link(hass, hass_ws_client)
    client = await hass_client()  # sends Home Assistant's login header and a cookie
    r = await client.get(url + "api/status", headers={"Cookie": "a=b"})
    assert r.status == 200
    assert (await r.json())["fw"] == "2.8.53"
    sent = {k.lower() for k in setup.last_headers}
    assert "authorization" not in sent and "cookie" not in sent


async def test_changes_need_the_pages_header(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    r = await client.post(url + "api/quick", data={"mode": "white"})
    assert r.status == 403  # the controller's own check still applies
    r = await client.post(url + "api/quick", data={"mode": "white"}, headers={"X-BLLED": "1"})
    assert r.status == 200
    assert setup.posts[-1] == ("/api/quick", {"mode": "white"})


async def test_preflight(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    r = await client.options(url + "api/quick", headers={
        "Origin": "null", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-blled"})
    assert r.status == 204
    assert "X-BLLED" in r.headers["Access-Control-Allow-Headers"]


async def test_upload_and_download(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    firmware = bytes(range(256)) * 6000  # ~1.5 MB, like a firmware file
    r = await client.post(url + "update", data=firmware,
                          headers={"X-BLLED": "1", "Content-Type": "application/octet-stream"})
    assert r.status == 200 and await r.text() == f"got {len(firmware)}"
    assert setup.uploads[-1] == firmware
    r = await client.get(url + "configfile.json")
    assert r.status == 200 and await r.read() == b'{"a":1}'
    assert "attachment" in r.headers["Content-Disposition"]


async def test_redirects_stay_in_the_tab(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    r = await client.get(url + "update", allow_redirects=False)
    assert r.status == 302 and r.headers["Location"] == url + "update?x=1"
    r = await client.get(url + "old", allow_redirects=False)
    assert r.headers["Location"] == url + "status#logCard"


async def test_live_status(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    async with client.ws_connect(url + "ws") as ws:
        first = await ws.receive_json(timeout=5)
        assert first["fw"] == "2.8.53"
        setup.status["percent"] = 42
        await setup.push()
        while True:
            msg = await ws.receive_json(timeout=5)
            if msg["percent"] == 42:
                break


async def test_old_firmware(hass: HomeAssistant, controller, hass_ws_client):
    await add(hass, controller.hostport)  # 2.8.50
    msg = await sessions(hass, hass_ws_client)
    (c,) = msg["result"]["controllers"]
    assert not c["supported"] and c["url"] is None and c["min_fw"] == panel.MIN_FW
    await unload_all(hass)


async def test_removing_controller_ends_links(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth):
    url = await link(hass, hass_ws_client)
    await unload_all(hass)
    assert panel.PANEL_PATH not in hass.data[frontend.DATA_PANELS]
    client = await hass_client_no_auth()
    r = await client.get(url)
    assert r.status == 401


async def test_link_ends_when_user_loses_admin(hass: HomeAssistant, setup, hass_ws_client, hass_client_no_auth,
                                               hass_admin_user):
    url = await link(hass, hass_ws_client)
    client = await hass_client_no_auth()
    assert (await client.get(url)).status == 200
    group = await hass.auth.async_get_group("system-users")
    hass_admin_user.groups = [group]
    hass_admin_user.invalidate_cache()
    assert (await client.get(url)).status == 401


def test_versions():
    assert panel.fw_supported("2.8.53") and panel.fw_supported("v2.9.0") and panel.fw_supported("2.8.53-lite")
    assert not panel.fw_supported("2.8.52") and not panel.fw_supported(None)
