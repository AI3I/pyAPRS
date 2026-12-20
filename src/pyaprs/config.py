"""Configuration model for pyAPRS."""
from __future__ import annotations

from dataclasses import dataclass, field
from dataclasses import fields as dataclass_fields
from pathlib import Path
import json
import secrets
import tempfile
from typing import Any

from .callsign import normalize_callsign

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]


@dataclass(slots=True)
class NodeConfig:
    call: str = "N0CALL-10"
    name: str = "pyAPRS Node"
    locator: str = ""
    latitude: float = 0.0
    longitude: float = 0.0


@dataclass(slots=True)
class KissConfig:
    transport: str = "disabled"
    tcp_host: str = "127.0.0.1"
    tcp_port: int = 8001
    default_port: int = 0
    # KISS timing sent to the TNC on every connect (ms; PERSIST 0-255). 0 = leave the TNC's own.
    txdelay_ms: int = 0
    txtail_ms: int = 0
    persist: int = 0
    slottime_ms: int = 0
    # Path to Dire Wolf's config, for the console's read-only view and conflict checks.
    direwolf_conf: str = ""


@dataclass(slots=True)
class WebConfig:
    """SysOp console and admin API listener (behind nginx at /sysop/)."""
    host: str = "127.0.0.1"
    port: int = 8080
    admin_token: str = ""
    admin_user: str = "SYSOP"
    admin_password_hash: str = ""
    # Days of heard packets kept in data/activity.sqlite3 (0 = keep everything).
    history_days: int = 30


@dataclass(slots=True)
class PublicWebConfig:
    """Public pages (map, packets, messages) on their own listener."""
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8081


@dataclass(slots=True)
class APRSISConfig:
    enabled: bool = False
    server: str = "rotate.aprs2.net"
    port: int = 14580
    passcode: str = ""
    filter: str = ""
    rf_to_is: bool = False
    is_to_rf_messages: bool = False
    is_to_rf_non_messages: bool = False      # not implemented
    # IS -> RF message gating: addressee must have been heard on RF this recently,
    # within this many digipeater hops.
    is_to_rf_window_minutes: int = 30
    is_to_rf_max_hops: int = 2


@dataclass(slots=True)
class DigipeaterConfig:
    enabled: bool = False
    alias: str = ""
    wide1_1: bool = False
    widen_n: bool = False
    max_hops: int = 2
    anti_flood_seconds: int = 30
    callsign_allow: str = ""
    callsign_deny: str = ""


@dataclass(slots=True)
class BeaconConfig:
    enabled: bool = False
    interval_seconds: int = 1800
    destination: str = "APRS"
    path: str = "WIDE1-1,WIDE2-1"
    text: str = ">pyAPRS Node"
    symbol_table: str = "I"
    symbol_code: str = "&"
    include_position: bool = True


@dataclass(slots=True)
class WeatherConfig:
    enabled: bool = False
    # disabled | ambient | wunderground | ecowitt | tempest | weatherlink
    source: str = "disabled"
    interval_seconds: int = 600
    api_key: str = ""            # Ambient/Ecowitt API key, WU API key, Tempest token, WeatherLink API key
    application_key: str = ""    # Ambient/Ecowitt application key
    api_secret: str = ""         # WeatherLink API secret
    station_id: str = ""         # WU station ID, Tempest station ID, WeatherLink station ID
    device_mac: str = ""         # Ambient (optional, picks a device) / Ecowitt (required)
    send_rf: bool = True
    send_aprs_is: bool = True
    path: str = "WIDE2-1"
    comment: str = ""


@dataclass(slots=True)
class TelemetryConfig:
    enabled: bool = False
    interval_seconds: int = 1800
    send_rf: bool = True
    send_aprs_is: bool = True
    path: str = "WIDE2-1"
    title: str = "pyAPRS Node"
    send_status: bool = True
    # JSON: {"analog": [5 x {source, path, name, unit, multiply, scale, offset}],
    #        "bits": [8 x {source, path, name, threshold}]}; empty = defaults
    channels: str = ""


@dataclass(slots=True)
class RemoteAccessConfig:
    kiss_tcp_output_enabled: bool = False
    kiss_tcp_output_port: int = 8100
    telnet_monitor_enabled: bool = False
    telnet_monitor_port: int = 8023


@dataclass(slots=True)
class ProfileConfig:
    name: str = "custom"


@dataclass(slots=True)
class SafetyConfig:
    rf_transmit_enabled: bool = False
    transmit_confirm_text: str = "TRANSMIT"


@dataclass(slots=True)
class AppConfig:
    node: NodeConfig = field(default_factory=NodeConfig)
    kiss: KissConfig = field(default_factory=KissConfig)
    web: WebConfig = field(default_factory=WebConfig)
    public_web: PublicWebConfig = field(default_factory=PublicWebConfig)
    aprs_is: APRSISConfig = field(default_factory=APRSISConfig)
    digipeater: DigipeaterConfig = field(default_factory=DigipeaterConfig)
    beacon: BeaconConfig = field(default_factory=BeaconConfig)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    remote: RemoteAccessConfig = field(default_factory=RemoteAccessConfig)
    profile: ProfileConfig = field(default_factory=ProfileConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    users: dict[str, str] = field(default_factory=dict)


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
        cfg.node.call = normalize_callsign(str(section.get("call", cfg.node.call)))
        cfg.node.name = str(section.get("name", cfg.node.name))
        cfg.node.locator = str(section.get("locator", cfg.node.locator))
        cfg.node.latitude = float(section.get("latitude", cfg.node.latitude))
        cfg.node.longitude = float(section.get("longitude", cfg.node.longitude))
    if "kiss" in data:
        section = data["kiss"]
        cfg.kiss.transport = str(section.get("transport", cfg.kiss.transport)).lower()
        cfg.kiss.tcp_host = str(section.get("tcp_host", cfg.kiss.tcp_host))
        cfg.kiss.tcp_port = int(section.get("tcp_port", cfg.kiss.tcp_port))
        cfg.kiss.default_port = int(section.get("default_port", cfg.kiss.default_port))
        for name in ("txdelay_ms", "txtail_ms", "persist", "slottime_ms"):
            setattr(cfg.kiss, name, max(0, int(section.get(name, getattr(cfg.kiss, name)) or 0)))
        cfg.kiss.direwolf_conf = str(section.get("direwolf_conf", cfg.kiss.direwolf_conf))
    if "web" in data:
        section = data["web"]
        cfg.web.host = str(section.get("host", cfg.web.host))
        cfg.web.port = int(section.get("port", cfg.web.port))
        cfg.web.admin_token = str(section.get("admin_token", cfg.web.admin_token))
        cfg.web.admin_user = str(section.get("admin_user", cfg.web.admin_user)).upper()
        cfg.web.admin_password_hash = str(
            section.get("admin_password_hash", cfg.web.admin_password_hash)
        )
        cfg.web.history_days = max(0, int(section.get("history_days", cfg.web.history_days) or 0))
    if "public_web" in data:
        section = data["public_web"]
        cfg.public_web.enabled = bool(section.get("enabled", cfg.public_web.enabled))
        cfg.public_web.host = str(section.get("host", cfg.public_web.host))
        cfg.public_web.port = int(section.get("port", cfg.public_web.port))
    if isinstance(data.get("users"), dict):
        cfg.users = {
            str(username).upper(): str(password_hash)
            for username, password_hash in data["users"].items()
        }
    if not cfg.users and cfg.web.admin_password_hash:
        cfg.users[cfg.web.admin_user.upper()] = cfg.web.admin_password_hash
    _load_section(data, "aprs_is", cfg.aprs_is)
    _load_section(data, "digipeater", cfg.digipeater)
    _load_section(data, "beacon", cfg.beacon)
    _load_section(data, "weather", cfg.weather)
    _load_section(data, "telemetry", cfg.telemetry)
    _load_section(data, "remote", cfg.remote)
    _load_section(data, "profile", cfg.profile)
    _load_section(data, "safety", cfg.safety)
    return cfg


def generate_admin_token() -> str:
    return secrets.token_urlsafe(32)


def _load_section(data: dict[str, Any], name: str, target: object) -> None:
    section = data.get(name)
    if not isinstance(section, dict):
        return
    for f in dataclass_fields(target):
        if f.name not in section:
            continue
        current = getattr(target, f.name)
        value = section[f.name]
        if isinstance(current, bool):
            setattr(target, f.name, bool(value))
        elif isinstance(current, float):
            setattr(target, f.name, float(value))
        elif isinstance(current, int):
            setattr(target, f.name, int(value))
        else:
            setattr(target, f.name, str(value))


WEATHER_SECRETS = ("api_key", "application_key", "api_secret")


def _weather_public(cfg: AppConfig) -> dict[str, Any]:
    out = _section_to_dict(cfg.weather)
    for key in WEATHER_SECRETS:
        out[f"{key}_set"] = bool(out.pop(key))
    return out


def _telemetry_public(cfg: AppConfig) -> dict[str, Any]:
    from dataclasses import asdict

    from .telemetry import load_channels   # local import: telemetry imports nothing from config

    out = _section_to_dict(cfg.telemetry)
    analog, bits = load_channels(cfg.telemetry.channels)
    out["effective_channels"] = {"analog": [asdict(c) for c in analog], "bits": [asdict(b) for b in bits]}
    return out


def config_to_dict(cfg: AppConfig) -> dict[str, Any]:
    return {
        "node": _section_to_dict(cfg.node),
        "kiss": _section_to_dict(cfg.kiss),
        "web": {
            "host": cfg.web.host,
            "port": cfg.web.port,
            "admin_user": cfg.web.admin_user,
            "history_days": cfg.web.history_days,
        },
        "public_web": _section_to_dict(cfg.public_web),
        "aprs_is": _section_to_dict(cfg.aprs_is),
        "digipeater": _section_to_dict(cfg.digipeater),
        "beacon": _section_to_dict(cfg.beacon),
        "weather": _weather_public(cfg),
        "telemetry": _telemetry_public(cfg),
        "remote": _section_to_dict(cfg.remote),
        "profile": _section_to_dict(cfg.profile),
        "safety": _section_to_dict(cfg.safety),
        "users": [{"username": username} for username in sorted(cfg.users)],
    }


def update_config_from_dict(cfg: AppConfig, data: dict[str, Any]) -> None:
    for name in (
        "node",
        "kiss",
        "aprs_is",
        "digipeater",
        "beacon",
        "weather",
        "telemetry",
        "remote",
        "profile",
        "safety",
    ):
        section = data.get(name)
        if isinstance(section, dict):
            _update_section(getattr(cfg, name), section)
    web = data.get("web")
    if isinstance(web, dict) and "history_days" in web:
        try:
            cfg.web.history_days = max(0, int(web["history_days"] or 0))
        except (TypeError, ValueError) as exc:
            raise ValueError("history_days must be a whole number of days") from exc
    cfg.node.call = normalize_callsign(cfg.node.call)
    cfg.web.admin_user = normalize_callsign(cfg.web.admin_user, allow_pseudo=True)


def save_config(path: str | Path, cfg: AppConfig) -> None:
    p = Path(path)
    sections = [
        ("node", cfg.node),
        ("kiss", cfg.kiss),
        ("web", cfg.web),
        ("public_web", cfg.public_web),
        ("aprs_is", cfg.aprs_is),
        ("digipeater", cfg.digipeater),
        ("beacon", cfg.beacon),
        ("weather", cfg.weather),
        ("telemetry", cfg.telemetry),
        ("remote", cfg.remote),
        ("profile", cfg.profile),
        ("safety", cfg.safety),
    ]
    lines: list[str] = []
    for name, section in sections:
        lines.append(f"[{name}]")
        for key, value in _section_to_dict(section, include_secrets=True).items():
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    if cfg.users:
        lines.append("[users]")
        for username, password_hash in sorted(cfg.users.items()):
            lines.append(f"{_toml_value(username)} = {_toml_value(password_hash)}")
        lines.append("")
    _atomic_write(p, "\n".join(lines))


def _section_to_dict(section: object, *, include_secrets: bool = False) -> dict[str, Any]:
    out = {}
    for f in dataclass_fields(section):
        if not include_secrets and f.name in {"admin_token", "admin_password_hash"}:
            continue
        out[f.name] = getattr(section, f.name)
    return out


def _update_section(section: object, values: dict[str, Any]) -> None:
    allowed = {f.name: f for f in dataclass_fields(section)}
    for key, value in values.items():
        if key not in allowed or key in {"admin_token", "admin_password_hash"}:
            continue
        if key in WEATHER_SECRETS and isinstance(section, WeatherConfig) and not str(value).strip():
            continue  # blank secret field in the console means "keep the saved one"
        current = getattr(section, key)
        if isinstance(current, bool):
            setattr(section, key, bool(value))
        elif isinstance(current, float):
            setattr(section, key, float(value))
        elif isinstance(current, int):
            setattr(section, key, int(value))
        else:
            setattr(section, key, str(value))


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def update_admin_password_hash(path: str | Path, password_hash: str) -> None:
    """Persist a new admin password hash in the TOML config file."""
    p = Path(path)
    text = p.read_text()
    lines = text.splitlines()
    in_web = False
    replaced = False
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_web and not replaced:
                out.append(f'admin_password_hash = "{password_hash}"')
                replaced = True
            in_web = stripped == "[web]"
        if in_web and stripped.startswith("admin_password_hash"):
            out.append(f'admin_password_hash = "{password_hash}"')
            replaced = True
        else:
            out.append(line)
    if in_web and not replaced:
        out.append(f'admin_password_hash = "{password_hash}"')
        replaced = True
    if not replaced:
        if out and out[-1].strip():
            out.append("")
        out.extend(["[web]", f'admin_password_hash = "{password_hash}"'])

    _atomic_write(p, "\n".join(out) + "\n")


def _atomic_write(p: Path, rendered: str) -> None:
    with tempfile.NamedTemporaryFile(
        "w",
        dir=str(p.parent),
        prefix=f".{p.name}.",
        delete=False,
    ) as tmp:
        tmp.write(rendered)
        tmp_path = Path(tmp.name)
    if p.exists():
        tmp_path.chmod(p.stat().st_mode & 0o777)
    tmp_path.replace(p)
