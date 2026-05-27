from __future__ import annotations

import json

from pyreporter.config import AppConfig
from pyreporter.web.app import WebApp
from pyreporter.web_server import HTTPRequest


def _request(path: str, *, method: str = "GET", body: bytes = b"", token: str = "") -> HTTPRequest:
    headers = {}
    if token:
        headers["authorization"] = f"Bearer {token}"
    return HTTPRequest(method=method, path=path, query="", headers=headers, body=body)


async def test_health_endpoint():
    app = WebApp(AppConfig())

    response = await app.handle_request(_request("/api/health"))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["ok"] is True


async def test_admin_status_requires_token():
    cfg = AppConfig()
    cfg.web.admin_token = "secret"
    app = WebApp(cfg)

    response = await app.handle_request(_request("/api/admin/status"))

    assert response is not None
    assert response.status == 401


async def test_admin_status_with_token():
    cfg = AppConfig()
    cfg.web.admin_token = "secret"
    cfg.node.call = "AI3I-10"
    app = WebApp(cfg)

    response = await app.handle_request(_request("/api/admin/status", token="secret"))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["node"]["call"] == "AI3I-10"
