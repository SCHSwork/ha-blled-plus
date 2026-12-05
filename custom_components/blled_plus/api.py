"""Talks to a BLLED Plus controller over its web API (the same one its own pages use)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=10)


class BlledError(Exception):
    """The controller couldn't be reached or refused the request."""


class BlledAuthError(BlledError):
    """The controller asked for a username and password, or rejected them."""


class BlledApi:
    """A BLLED Plus controller at host[:port]."""

    def __init__(self, session: aiohttp.ClientSession, host: str, username: str = "", password: str = "") -> None:
        self._session = session
        self.host = host.strip().rstrip("/").removeprefix("http://")
        self._auth = aiohttp.BasicAuth(username, password) if username and password else None

    @property
    def base(self) -> str:
        return f"http://{self.host}"

    @property
    def session(self) -> aiohttp.ClientSession:
        return self._session

    @property
    def auth(self) -> aiohttp.BasicAuth | None:
        """The controller's login, if it has one."""
        return self._auth

    async def _request(self, method: str, path: str, data: dict[str, Any] | None = None) -> aiohttp.ClientResponse:
        # Changes need the X-BLLED header: the controller refuses them otherwise, so a web page on
        # another site can't change it from someone's browser.
        headers = {"X-BLLED": "1"} if method == "POST" else None
        try:
            resp = await self._session.request(
                method, self.base + path, data=data, headers=headers, auth=self._auth, timeout=TIMEOUT
            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise BlledError(f"Couldn't reach {self.host}: {err}") from err
        if resp.status == 401:
            resp.release()
            raise BlledAuthError("The controller needs its username and password")
        return resp

    async def _json(self, path: str) -> dict[str, Any]:
        resp = await self._request("GET", path)
        try:
            if resp.status != 200:
                raise BlledError(f"{path} answered {resp.status}")
            return await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as err:
            raise BlledError(f"Unexpected answer from {path}: {err}") from err
        finally:
            resp.release()

    async def _post(self, path: str, data: dict[str, Any] | None = None, ok=(200, 202)) -> str:
        resp = await self._request("POST", path, data or {})
        try:
            text = await resp.text()
        finally:
            resp.release()
        if resp.status not in ok:
            raise BlledError(text.strip() or f"{path} answered {resp.status}")
        return text

    async def status(self) -> dict[str, Any]:
        return await self._json("/api/status")

    async def set_strip(self, mode: str | None = None, brightness: int | None = None) -> None:
        data: dict[str, Any] = {}
        if mode is not None:
            data["mode"] = mode
        if brightness is not None:
            data["brightness"] = max(0, min(100, int(brightness)))
        await self._post("/api/quick", data)

    async def dismiss_error(self) -> None:
        await self._post("/api/dismiss-error")

    async def restart(self) -> None:
        await self._post("/api/restart")

    async def reconnect_printer(self) -> None:
        await self._post("/api/reconnect")

    async def update_state(self) -> dict[str, Any]:
        return await self._json("/api/github-update")

    async def start_update(self, what: str) -> None:
        """what: 'check' or 'install'."""
        await self._post("/api/github-update", {"do": what})

    async def error_descriptions(self) -> dict[str, Any] | None:
        """The table of what printer error codes mean (full edition serves it; lite doesn't)."""
        try:
            return await self._json("/hms.json")
        except BlledError:
            return None

    async def listen(self, on_status: Callable[[dict[str, Any]], Awaitable[None] | None], stop: asyncio.Event) -> None:
        """Follow the live status the controller pushes (/ws) until stop is set. Reconnects by itself."""
        delay = 2
        while not stop.is_set():
            try:
                async with self._session.ws_connect(
                    f"ws://{self.host}/ws", auth=self._auth, heartbeat=30, timeout=aiohttp.ClientWSTimeout(ws_close=10)
                ) as ws:
                    delay = 2
                    _LOGGER.debug("Live connection to %s open", self.host)
                    async for msg in ws:
                        if stop.is_set():
                            break
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                data = json.loads(msg.data)
                            except ValueError:
                                continue
                            if isinstance(data, dict):
                                r = on_status(data)
                                if asyncio.iscoroutine(r):
                                    await r
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - keep trying whatever went wrong
                _LOGGER.debug("Live connection to %s: %s", self.host, err)
            if stop.is_set():
                break
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 60)
