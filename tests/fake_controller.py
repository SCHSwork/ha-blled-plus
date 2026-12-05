"""A stand-in for a BLLED Plus controller: the same API, with state the tests can change."""

from __future__ import annotations

import asyncio
import base64
import json

from aiohttp import WSMsgType, web


class FakeController:
    def __init__(self, login: tuple[str, str] | None = None, edition: str = "full") -> None:
        self.login = login
        self.status = {
            "fw": "2.8.50", "edition": edition, "host": "blled", "mac": "AA:BB:CC:DD:EE:01", "serial": "00M09C451402242",
            "printerConnection": True, "gcodeState": "IDLE", "percent": 0, "doorOpen": False, "chamberLight": False,
            "brightness": 80, "mode": "auto", "ledRGB": "#000000", "ledWW": 255, "ledCW": 255, "ledFx": "solid",
            "workLight": False, "quietActive": False, "hms": "", "wifi_rssi": -55, "restartWhy": "Power on", "heap": 140000,
            "chamberTemp": 31, "h2": False,
        }
        if edition == "full":
            self.status["canDismiss"] = True
        self.update = {"state": "idle", "busy": False, "running": "2.8.50", "latest": "v2.8.50", "newer": False,
                       "bytes": 0, "total": 0, "error": "", "checkedAgo": 10}
        self.posts: list[tuple[str, dict]] = []
        self.refused = 0
        self.sockets: list[web.WebSocketResponse] = []
        self.dismissed = None
        self.app = web.Application(client_max_size=8 * 1024 * 1024)  # firmware uploads
        r = self.app.router
        r.add_get("/api/status", self._status)
        r.add_get("/ws", self._ws)
        r.add_get("/api/github-update", self._gh_get)
        r.add_post("/api/github-update", self._gh_post)
        r.add_post("/api/quick", self._quick)
        r.add_post("/api/dismiss-error", self._dismiss)
        r.add_post("/api/restart", self._simple)
        r.add_post("/api/reconnect", self._simple)
        if edition == "full":
            r.add_get("/hms.json", self._hms)
        r.add_get("/github/hms_en.json", self._hms_public)  # stands in for the copy on GitHub
        # The controller's own pages (what the sidebar tab shows)
        self.uploads: list[bytes] = []
        r.add_get("/", self._page)
        r.add_get("/style.css", self._css)
        r.add_get("/update", self._update_page)
        r.add_post("/update", self._upload)
        r.add_get("/configfile.json", self._backup)
        r.add_get("/old", self._old)
        self.runner: web.AppRunner | None = None
        self.port = 0

    async def start(self) -> str:
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        return f"127.0.0.1:{self.port}"

    async def stop(self) -> None:
        for ws in list(self.sockets):
            await ws.close()
        if self.runner:
            await self.runner.cleanup()

    def _authorized(self, request: web.Request) -> bool:
        if not self.login:
            return True
        h = request.headers.get("Authorization", "")
        want = "Basic " + base64.b64encode(f"{self.login[0]}:{self.login[1]}".encode()).decode()
        return h == want

    def _check(self, request: web.Request, post: bool) -> web.Response | None:
        if not self._authorized(request):
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="Login Required"'})
        if post and "X-BLLED" not in request.headers:
            self.refused += 1
            return web.Response(status=403, text="Refused: use the controller's own pages.")
        return None

    async def push(self) -> None:
        """What the controller does every second while someone is connected."""
        for ws in list(self.sockets):
            if not ws.closed:
                await ws.send_str(json.dumps(self.status))

    async def _status(self, request):
        self.last_headers = dict(request.headers)
        return self._check(request, False) or web.json_response(self.status)

    async def _ws(self, request):
        if not self._authorized(request):
            return web.Response(status=401)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        await ws.send_str(json.dumps(self.status))
        async for msg in ws:
            if msg.type == WSMsgType.ERROR:
                break
        self.sockets.remove(ws)
        return ws

    async def _quick(self, request):
        if (r := self._check(request, True)):
            return r
        data = dict(await request.post())
        self.posts.append(("/api/quick", data))
        if "mode" in data:
            if data["mode"] not in ("auto", "white", "rainbow"):
                return web.Response(status=400, text="Unknown mode")
            self.status["mode"] = {"auto": "auto", "white": "maintenance", "rainbow": "rgbcycle"}[data["mode"]]
        if "brightness" in data:
            self.status["brightness"] = max(0, min(100, int(data["brightness"])))
        await self.push()
        return web.Response(text="OK")

    async def _dismiss(self, request):
        if (r := self._check(request, True)):
            return r
        if not self.status.get("hms"):
            return web.Response(status=409, text="No error to dismiss")
        self.dismissed = self.status.get("hmsCode")
        self.status["hms"] = ""
        self.status.pop("hmsCode", None)
        self.posts.append(("/api/dismiss-error", {}))
        await self.push()
        return web.Response(text="Dismissed")

    async def _simple(self, request):
        if (r := self._check(request, True)):
            return r
        self.posts.append((request.path, {}))
        return web.Response(text="OK")

    async def _gh_get(self, request):
        return self._check(request, False) or web.json_response(self.update)

    async def _gh_post(self, request):
        if (r := self._check(request, True)):
            return r
        data = dict(await request.post())
        self.posts.append(("/api/github-update", data))
        if data.get("do") == "install":
            asyncio.get_running_loop().create_task(self._install())
        return web.Response(status=202, text="Started")

    async def _install(self):
        self.update.update(busy=True, state="downloading", total=1_400_000, bytes=0)
        for b in (350_000, 700_000, 1_400_000):
            await asyncio.sleep(0.3)
            self.update["bytes"] = b
        self.update["state"] = "installed"
        await asyncio.sleep(0.3)
        new = self.update["latest"].lstrip("v")
        self.status["fw"] = new
        self.update.update(busy=False, state="idle", running=new, newer=False)

    async def _hms_public(self, request):
        return web.json_response({"h": {"0300020000010001": "From GitHub: nozzle temperature abnormal."}, "e": {}, "w": {}})

    async def _hms(self, request):
        table = {"h": {"0300020000010001": "The nozzle temperature is abnormal; the heater may have a short circuit."},
                 "e": {"0300800C": "Skipped steps were detected."}, "w": {}}
        return self._check(request, False) or web.json_response(table)

    async def _page(self, request):
        if (r := self._check(request, False)):
            return r
        return web.Response(text="<html><a href=\"status\">Status</a></html>", content_type="text/html",
                            headers={"Set-Cookie": "x=1"})

    async def _css(self, request):
        return self._check(request, False) or web.Response(text="body{}", content_type="text/css")

    async def _update_page(self, request):
        # Opened by name: the real one sends people to its IP address
        if request.query.get("x") != "1":
            raise web.HTTPFound(f"http://127.0.0.1:{self.port}/update?x=1")
        return web.Response(text="update page")

    async def _upload(self, request):
        if (r := self._check(request, True)):
            return r
        body = await request.read()
        self.uploads.append(body)
        return web.Response(text=f"got {len(body)}")

    async def _backup(self, request):
        return self._check(request, False) or web.Response(
            body=b'{"a":1}', content_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="blled.json"'})

    async def _old(self, request):
        raise web.HTTPFound("/status#logCard")
