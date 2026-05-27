"""pyReporter web administration app."""
from __future__ import annotations

import json
from pathlib import Path

from .. import __version__
from ..config import AppConfig
from ..web_server import HTTPRequest, HTTPResponse

_STATIC_DIR = Path(__file__).parent / "static"


class WebApp:
    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self.static_dir = _STATIC_DIR

    async def handle_request(self, req: HTTPRequest) -> HTTPResponse | None:
        path = req.path.rstrip("/") or "/"
        if path == "/api/health":
            return HTTPResponse.json({"ok": True, "version": __version__})
        if path == "/api/admin/login" and req.method == "POST":
            return self._login(req)
        if path == "/api/admin/status" and req.method == "GET":
            if not self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json(self._status())
        return None

    def _login(self, req: HTTPRequest) -> HTTPResponse:
        if not self._cfg.web.admin_token:
            return HTTPResponse.json(
                {"error": "admin_token is not configured"},
                status=503,
            )
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        if body.get("token") != self._cfg.web.admin_token:
            return HTTPResponse.json({"error": "Unauthorized"}, status=401)
        return HTTPResponse.json({"ok": True, "token": self._cfg.web.admin_token})

    def _authorized(self, req: HTTPRequest) -> bool:
        if not self._cfg.web.admin_token:
            return False
        return req.bearer_token() == self._cfg.web.admin_token

    def _status(self) -> dict:
        return {
            "node": {
                "call": self._cfg.node.call,
                "name": self._cfg.node.name,
                "locator": self._cfg.node.locator,
            },
            "kiss": {
                "transport": self._cfg.kiss.transport,
                "tcp_host": self._cfg.kiss.tcp_host,
                "tcp_port": self._cfg.kiss.tcp_port,
                "default_port": self._cfg.kiss.default_port,
            },
            "aprs": {
                "runtime": "scaffold",
                "receive": "not implemented",
                "aprs_is": "not implemented",
            },
            "version": __version__,
        }
