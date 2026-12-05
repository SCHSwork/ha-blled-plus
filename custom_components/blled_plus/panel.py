"""The controller's own pages in a "BLLED Plus" tab in Home Assistant's sidebar.

Home Assistant passes the pages through from the controller, so they work wherever Home
Assistant does (also away from home) and the controller itself stays private on the home network.

How it's kept safe:
- The tab is for administrators only. When it opens, it asks Home Assistant (over its own
  logged-in connection) for a session link; only administrators get one.
- The link carries a long random key. Without a current key nothing is passed through. A key ends
  after a while unused, after a day at most, and as soon as its user is no longer an active
  administrator.
- The controller's pages run sandboxed: they can't read Home Assistant's login or anything else on
  the Home Assistant page around them, even though they come from the same address.
- Home Assistant adds the controller's username and password itself; they never reach the browser.
- Only the controller of that config entry can be reached this way, never another address.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp
import voluptuous as vol
from aiohttp import web
from yarl import URL

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PANEL_PATH = "blled-plus"
PANEL_ELEMENT = "blled-plus-panel"
PROXY_PREFIX = "/api/blled_plus/ui"
STATIC_URL = "/blled_plus_static"
PANEL_JS = Path(__file__).parent / "frontend" / "blled-plus-panel.js"

# The controller's pages work from any address (not only from the root of a web server) from
# this firmware on
MIN_FW = "2.8.53"

SESSION_IDLE = 2 * 3600  # seconds a session link keeps working unused
SESSION_MAX = 24 * 3600  # and at most, however much it's used

# Request headers that go on to the controller. Everything else (Home Assistant's cookies, the
# browser's login header...) stays here.
FORWARD_REQUEST = ("Accept", "Content-Type", "Content-Length", "X-BLLED")
# Response headers that come back from the controller
FORWARD_RESPONSE = ("Content-Type", "Content-Disposition")

SANDBOX = "allow-scripts allow-forms allow-modals allow-downloads allow-popups"
SECURITY_HEADERS = {
    # The pages run in a sandbox of their own, also when opened in a new browser tab
    "Content-Security-Policy": f"sandbox {SANDBOX}; frame-ancestors 'self'",
    # The key is in the address: never tell other sites the address
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    # Sandboxed pages have no address of their own, so to the browser their requests come from
    # elsewhere. The key in the address is what lets them in, not cookies or a login, so any
    # origin may read the answers.
    "Access-Control-Allow-Origin": "*",
}

DATA_SESSIONS = f"{DOMAIN}_panel_sessions"
DATA_SETUP = f"{DOMAIN}_panel_setup"


def fw_tuple(v: str | None) -> tuple[int, ...]:
    out = []
    for part in str(v or "").lstrip("vV").split("."):
        digits = "".join(c for c in part if c.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


def fw_supported(v: str | None) -> bool:
    return fw_tuple(v) >= fw_tuple(MIN_FW)


@dataclass
class Session:
    entry_id: str
    user_id: str
    created: float
    last_used: float


class Sessions:
    """Session keys for the tab, kept only in memory (a restart ends them all)."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def _prune(self, now: float) -> None:
        for key in [k for k, s in self._sessions.items() if self._expired(s, now)]:
            del self._sessions[key]

    @staticmethod
    def _expired(s: Session, now: float) -> bool:
        return now - s.last_used > SESSION_IDLE or now - s.created > SESSION_MAX

    def create(self, entry_id: str, user_id: str) -> str:
        now = time.monotonic()
        self._prune(now)
        key = secrets.token_urlsafe(32)
        self._sessions[key] = Session(entry_id, user_id, now, now)
        return key

    async def check(self, hass: HomeAssistant, key: str) -> Session | None:
        s = self._sessions.get(key)
        if s is None:
            return None
        now = time.monotonic()
        if self._expired(s, now):
            del self._sessions[key]
            return None
        user = await hass.auth.async_get_user(s.user_id)
        if user is None or not user.is_active or not user.is_admin:
            del self._sessions[key]
            return None
        s.last_used = now
        return s

    def end_entry(self, entry_id: str) -> None:
        for key in [k for k, s in self._sessions.items() if s.entry_id == entry_id]:
            del self._sessions[key]


def _loaded_entries(hass: HomeAssistant) -> list:
    return [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]


async def async_setup_panel(hass: HomeAssistant) -> None:
    """Once per Home Assistant run: the pass-through, the panel's script and its command."""
    if hass.data.get(DATA_SETUP):
        return
    hass.data[DATA_SETUP] = True
    hass.data[DATA_SESSIONS] = Sessions()
    await hass.http.async_register_static_paths(
        [StaticPathConfig(f"{STATIC_URL}/blled-plus-panel.js", str(PANEL_JS), False)]
    )
    # Added straight to the web server, not as a Home Assistant view: the views' cross-site rules
    # would answer the sandboxed pages' preflight requests themselves (and refuse them)
    proxy = BlledProxy(hass)
    hass.http.app.router.add_route("*", PROXY_PREFIX + "/{key}/{path:.*}", proxy.handle)
    websocket_api.async_register_command(hass, ws_panel_sessions)


async def async_show_panel(hass: HomeAssistant) -> None:
    """Put the tab in the sidebar (when the first controller is set up)."""
    if PANEL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    version = int(PANEL_JS.stat().st_mtime)  # new script after an update, not the browser's old copy
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="BLLED Plus",
        sidebar_icon="mdi:led-strip-variant",
        module_url=f"{STATIC_URL}/blled-plus-panel.js?v={version}",
        require_admin=True,
    )


@callback
def async_entry_unloaded(hass: HomeAssistant, entry_id: str) -> None:
    """A controller was removed or unloaded: end its sessions, and take the tab away with the last one."""
    sessions: Sessions | None = hass.data.get(DATA_SESSIONS)
    if sessions:
        sessions.end_entry(entry_id)
    if not [e for e in _loaded_entries(hass) if e.entry_id != entry_id]:
        frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)


@websocket_api.websocket_command({vol.Required("type"): "blled_plus/panel_sessions"})
@websocket_api.require_admin
@callback
def ws_panel_sessions(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """The controllers, each with a fresh session link for the tab."""
    sessions: Sessions = hass.data[DATA_SESSIONS]
    controllers = []
    for entry in _loaded_entries(hass):
        status = entry.runtime_data.data or {}
        fw = status.get("fw")
        ok = fw_supported(fw)
        controllers.append({
            "entry_id": entry.entry_id,
            "title": entry.title,
            "fw": fw,
            "supported": ok,
            "min_fw": MIN_FW,
            "url": f"{PROXY_PREFIX}/{sessions.create(entry.entry_id, connection.user.id)}/" if ok else None,
        })
    connection.send_result(msg["id"], {"controllers": controllers})


def _reply(status: int, text: str) -> web.Response:
    return web.Response(status=status, text=text, headers=SECURITY_HEADERS)


class BlledProxy:
    """Passes the tab's requests on to the controller of its session.

    No Home Assistant login on these requests (a page in a sandboxed frame can't send one): the
    session key in the address is checked instead, on every request.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def handle(self, request: web.Request) -> web.StreamResponse:
        key, path = request.match_info["key"], request.match_info["path"]
        if request.method == "OPTIONS":
            # The sandboxed pages' requests count as coming from another site, so the browser asks
            # first before sending ones with the X-BLLED header or an upload
            return web.Response(status=204, headers={
                **SECURITY_HEADERS,
                "Access-Control-Allow-Methods": "GET, POST",
                "Access-Control-Allow-Headers": "X-BLLED, Content-Type",
                "Access-Control-Max-Age": "600",
            })
        if request.method not in ("GET", "HEAD", "POST"):
            return _reply(405, "Not allowed.")
        return await self._handle(request, key, path)

    async def _handle(self, request: web.Request, key: str, path: str) -> web.StreamResponse:
        hass = self.hass
        sessions: Sessions = hass.data[DATA_SESSIONS]
        session = await sessions.check(hass, key)
        if session is None:
            return _reply(401, "This BLLED Plus page has expired. Open BLLED Plus from the sidebar again.")
        entry = hass.config_entries.async_get_entry(session.entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return _reply(404, "This controller isn't set up in Home Assistant anymore.")
        api = entry.runtime_data.api
        prefix = f"{PROXY_PREFIX}/{key}"
        # The rest of the address, exactly as the page asked for it, on the controller
        if not request.rel_url.raw_path.startswith(prefix + "/"):
            return _reply(404, "Not found.")
        rest = request.rel_url.raw_path[len(prefix):]
        query = request.rel_url.raw_query_string
        target = URL(api.base + rest + (f"?{query}" if query else ""), encoded=True)

        if request.method == "GET" and request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._websocket(request, api, target.with_scheme("ws"))

        headers = {h: request.headers[h] for h in FORWARD_REQUEST if h in request.headers}
        data = request.content if request.method == "POST" else None
        try:
            resp = await api.session.request(
                request.method, target, headers=headers, data=data, auth=api.auth, allow_redirects=False,
                # Uploads and downloads can take a while; only a controller that stops answering ends them
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=60),
            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.debug("Passing %s on to %s: %s", path, api.host, err)
            return _reply(502, "Couldn't reach the controller.")

        try:
            if resp.status == 401:
                return _reply(502, "The controller didn't accept its username and password. "
                                   "Update them in Home Assistant (BLLED Plus → Reconfigure).")
            out_headers = {h: resp.headers[h] for h in FORWARD_RESPONSE if h in resp.headers}
            out_headers.update(SECURITY_HEADERS)
            if 300 <= resp.status < 400 and "Location" in resp.headers:
                # The controller sends people to its own addresses ("/wifi", "http://<its IP>/update"):
                # keep them in the tab
                loc = URL(resp.headers["Location"])
                out_headers["Location"] = prefix + (loc.raw_path_qs or "/") + (f"#{loc.raw_fragment}" if loc.raw_fragment else "")
            out = web.StreamResponse(status=resp.status, headers=out_headers)
            await out.prepare(request)
            try:
                async for chunk in resp.content.iter_chunked(16384):
                    await out.write(chunk)
                await out.write_eof()
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError) as err:
                # Already partly sent: all that's left is to stop
                _LOGGER.debug("Passing %s on from %s: %s", path, api.host, err)
            return out
        finally:
            resp.release()

    async def _websocket(self, request: web.Request, api, target: URL) -> web.StreamResponse:
        """The live status and the log: connect to the controller, then pass messages both ways."""
        try:
            upstream = await api.session.ws_connect(
                target, auth=api.auth, heartbeat=30, timeout=aiohttp.ClientWSTimeout(ws_close=10)
            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.debug("Live connection to %s: %s", api.host, err)
            return _reply(502, "Couldn't reach the controller.")
        downstream = web.WebSocketResponse(heartbeat=30)
        await downstream.prepare(request)

        async def pipe(src, dst) -> None:
            async for msg in src:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await dst.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await dst.send_bytes(msg.data)
                else:
                    break

        tasks = [asyncio.create_task(pipe(upstream, downstream)), asyncio.create_task(pipe(downstream, upstream))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await upstream.close()
            await downstream.close()
        return downstream
