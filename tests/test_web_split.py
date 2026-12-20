"""SysOp console (8080) and public pages (8081) on separate listeners."""
from __future__ import annotations

import asyncio
import json

import pytest

from pyaprs.config import AppConfig, load_config, save_config
from pyaprs.web.app import WebApp
from pyaprs.web_server import HTTPRequest, HTTPServer

def _req(path: str, host: str = "piaprs:8081") -> HTTPRequest:
    return HTTPRequest(method="GET", path=path, query="", headers={"host": host}, body=b"")

def test_defaults_match_pycluster_ports():
    cfg = AppConfig()
    assert (cfg.web.port, cfg.public_web.port, cfg.public_web.enabled) == (8080, 8081, True)

def test_public_web_section_round_trips(tmp_path):
    cfg = AppConfig()
    cfg.public_web.host = "0.0.0.0"
    cfg.public_web.port = 9081
    path = tmp_path / "pyaprs.toml"
    save_config(path, cfg)
    loaded = load_config(path)
    assert (loaded.public_web.host, loaded.public_web.port) == ("0.0.0.0", 9081)

async def test_public_listener_hides_console_and_admin_api():
    app = WebApp(AppConfig())
    redirect = await app.handle_public_request(_req("/sysop"))
    assert redirect.status == 302 and redirect.headers["location"] == "http://piaprs:8080/"
    assert (await app.handle_public_request(_req("/api/admin/config"))).status == 404
    health = await app.handle_public_request(_req("/api/health"))
    assert json.loads(health.body)["public_port"] == 8081

async def test_console_listener_answers_with_and_without_sysop_prefix(tmp_path):
    (tmp_path / "sysop.html").write_text("console", encoding="utf-8")
    (tmp_path / "sysop.js").write_text("js", encoding="utf-8")
    app = WebApp(AppConfig())
    server = HTTPServer("127.0.0.1", 0, app.handle_request, static_dir=tmp_path,
                        strip_prefix="/sysop", index_file="sysop.html")
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    try:
        async def get(path: str) -> bytes:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            data = await reader.read()
            writer.close()
            return data
        for path in ("/", "/sysop", "/sysop/"):
            assert (await get(path)).endswith(b"console")
        assert (await get("/sysop/sysop.js")).endswith(b"js")
        assert b'"ok": true' in await get("/sysop/api/health")
    finally:
        await server.stop()
