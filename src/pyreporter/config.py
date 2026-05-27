"""Configuration model for pyReporter."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import secrets

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]


@dataclass(slots=True)
class NodeConfig:
    call: str = "N0CALL-10"
    name: str = "pyReporter APRS Node"
    locator: str = ""


@dataclass(slots=True)
class KissConfig:
    transport: str = "disabled"
    tcp_host: str = "127.0.0.1"
    tcp_port: int = 8001
    default_port: int = 0


@dataclass(slots=True)
class WebConfig:
    host: str = "127.0.0.1"
    port: int = 8090
    admin_token: str = ""


@dataclass(slots=True)
class AppConfig:
    node: NodeConfig = field(default_factory=NodeConfig)
    kiss: KissConfig = field(default_factory=KissConfig)
    web: WebConfig = field(default_factory=WebConfig)


def load_config(path: str | Path | None = None) -> AppConfig:
    cfg = AppConfig()
    if path is None:
        return cfg
    p = Path(path)
    if not p.exists():
        return cfg
    with p.open("rb") as f:
        data = tomllib.load(f)
    if "node" in data:
        section = data["node"]
        cfg.node.call = str(section.get("call", cfg.node.call)).upper()
        cfg.node.name = str(section.get("name", cfg.node.name))
        cfg.node.locator = str(section.get("locator", cfg.node.locator))
    if "kiss" in data:
        section = data["kiss"]
        cfg.kiss.transport = str(section.get("transport", cfg.kiss.transport)).lower()
        cfg.kiss.tcp_host = str(section.get("tcp_host", cfg.kiss.tcp_host))
        cfg.kiss.tcp_port = int(section.get("tcp_port", cfg.kiss.tcp_port))
        cfg.kiss.default_port = int(section.get("default_port", cfg.kiss.default_port))
    if "web" in data:
        section = data["web"]
        cfg.web.host = str(section.get("host", cfg.web.host))
        cfg.web.port = int(section.get("port", cfg.web.port))
        cfg.web.admin_token = str(section.get("admin_token", cfg.web.admin_token))
    return cfg


def generate_admin_token() -> str:
    return secrets.token_urlsafe(32)
