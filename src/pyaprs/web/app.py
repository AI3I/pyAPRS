"""pyAPRS web administration app."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
import signal
import time
from typing import Any

from .. import __version__
from ..aprs import parse_ax25_ui
from ..auth import hash_password, verify_password
from ..telemetry import metric_catalog
from ..weather import PROVIDERS as WEATHER_PROVIDERS, WeatherError
from ..ax25.frame import AX25Frame
from ..callsign import normalize_callsign
from ..config import (
    AppConfig,
    config_to_dict,
    save_config,
    update_admin_password_hash,
    update_config_from_dict,
)
from ..grid import grid_from_latlon, latlon_from_grid
from ..policy import DigipeaterPolicy
from ..runtime import aprs_is_passcode, parse_aprs_is_line, test_aprs_is_connection
from ..direwolf import apply_kiss_params, direwolf_report, probe_kiss
from ..upgrade_manager import (
    detect_upgrade_availability,
    queue_upgrade_request,
    read_upgrade_status,
    repo_root_from_config,
    source_repo_root,
    upgrade_paths,
)

LOG = logging.getLogger(__name__)
from ..runtime import build_beacon_packet, test_kiss_tcp_connection
from ..store import APRSHeardStore
from ..web_server import HTTPRequest, HTTPResponse
from .auth import SessionStore

_STATIC_DIR = Path(__file__).parent / "static"

_INJECT_SAMPLES = {
    "position": "TEST-7>APRS,WIDE1-1:!4000.00N/07500.00W>Injected position",
    "weather": "WXTEST>APRS,TCPIP*:!4000.00N/07500.00W_c180s006g012t068h50b10085",
    "object": "TEST-7>APRS:;MEETING  *052712z4000.00N/07500.00W>Injected object",
    "item": "TEST-7>APRS:)NODE!4000.00N/07500.00W>Injected item",
    "message": "TEST-7>APRS::SYSOP    :Injected message",
    "mic-e": "TEST-9>S32U6T:'\x91:(\x1c\x1c\x1c>/Injected Mic-E",
}


class WebApp:
    def __init__(
        self,
        cfg: AppConfig,
        *,
        heard: APRSHeardStore | None = None,
        receiver: Any = None,
        aprs_is: Any = None,
        beacon: Any = None,
        weather: Any = None,
        telemetry: Any = None,
        config_path: str | Path | None = None,
    ) -> None:
        self._cfg = cfg
        self._heard = heard or APRSHeardStore()
        self._receiver = receiver
        self._aprs_is = aprs_is
        self._beacon = beacon
        self._weather = weather
        self._telemetry = telemetry
        self._sessions = SessionStore()
        self._config_path = Path(config_path) if config_path else None
        self.static_dir = _STATIC_DIR
        self._started_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self._repo_root = repo_root_from_config(self._config_path)
        self._upgrade_paths = upgrade_paths(self._repo_root)

    async def handle_public_request(self, req: HTTPRequest) -> HTTPResponse | None:
        """The public listener: everything except the console and admin API."""
        path = req.path.rstrip("/") or "/"
        if path == "/sysop" or path.startswith("/sysop/") or path == "/admin":
            # Behind nginx /sysop never reaches this listener; directly, send
            # the browser to the console's own port on the same host.
            host = req.header("host").rsplit(":", 1)[0] or "localhost"
            return HTTPResponse.redirect(f"http://{host}:{self._cfg.web.port}/")
        if path == "/api/admin" or path.startswith("/api/admin/"):
            return HTTPResponse.not_found()
        return await self.handle_request(req)

    async def handle_request(self, req: HTTPRequest) -> HTTPResponse | None:
        path = req.path.rstrip("/") or "/"
        if path == "/sysop" and req.method == "GET":
            return HTTPResponse(
                headers={"content-type": "text/html; charset=utf-8"},
                body=(_STATIC_DIR / "sysop.html").read_bytes(),
            )
        if path == "/api/health":
            return HTTPResponse.json({
                "ok": True, "version": __version__,
                "sysop_port": self._cfg.web.port,
                "public_port": self._cfg.public_web.port if self._cfg.public_web.enabled else None,
            })
        if path == "/api/activity" and req.method == "GET":
            return HTTPResponse.json(self._activity())
        if path == "/api/messages" and req.method == "GET":
            return HTTPResponse.json({
                **self._public_status(),
                "messages": self._heard.messages(limit=100),
                "aprs_is_messages": self._heard.messages(limit=100, channel="aprs-is"),
                "version": __version__,
            })
        if path.startswith("/api/stations/") and req.method == "GET":
            call = path.rsplit("/", 1)[-1]
            detail = self._heard.station_detail(call)
            if detail is None:
                return HTTPResponse.not_found("station not found")
            return HTTPResponse.json(detail)
        if path == "/api/aprs-is/passcode" and req.method == "GET":
            return self._aprs_is_passcode(req)
        if path == "/api/admin/login" and req.method == "POST":
            return await self._login(req)
        if path == "/api/admin/logout" and req.method == "POST":
            return await self._logout(req)
        if path == "/api/admin/password" and req.method == "POST":
            sess = await self._session(req)
            if sess is None:
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._change_password(req, sess.username)
        if path == "/api/admin/users" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            sess = await self._session(req)
            return HTTPResponse.json({
                "users": self._users(),
                "current_user": sess.username.upper() if sess else "",
            })
        if path == "/api/admin/users" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._create_user(req)
        if path.startswith("/api/admin/users/") and req.method == "DELETE":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            username = path.rsplit("/", 1)[-1]
            sess = await self._session(req)
            if sess and sess.username.upper() == username.strip().upper():
                return HTTPResponse.bad_request("you cannot delete the account you are logged in as")
            return self._delete_user(username)
        if path == "/api/admin/config" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json({"config": config_to_dict(self._cfg)})
        if path == "/api/admin/config" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._save_config(req)
        if path == "/api/admin/grid/from-latlon" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._grid_from_latlon(req)
        if path == "/api/admin/grid/to-latlon" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._grid_to_latlon(req)
        if path == "/api/admin/aprs-is/passcode" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            call = req.query_params.get("call", self._cfg.node.call)
            return self._aprs_is_passcode(req, call=call)
        if path == "/api/admin/aprs-is/filter" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            radius = int(req.query_params.get("radius", "100") or "100")
            if radius <= 0:
                return HTTPResponse.bad_request("radius must be positive")
            if not self._cfg.node.latitude or not self._cfg.node.longitude:
                return HTTPResponse.bad_request("node latitude/longitude are required")
            return HTTPResponse.json({
                "filter": f"r/{self._cfg.node.latitude:.5f}/{self._cfg.node.longitude:.5f}/{radius}",
            })
        if path == "/api/admin/aprs-is/test" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return await self._test_aprs_is(req)
        if path == "/api/admin/aprs-is/receive-only" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._setup_aprs_is_receive_only(req)
        if path == "/api/admin/direwolf" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json(await self._direwolf_report())
        if path == "/api/admin/direwolf/apply" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            k = self._cfg.kiss
            if k.transport != "tcp":
                return HTTPResponse.json({"ok": False, "error": "The radio connection is off."})
            return HTTPResponse.json(await apply_kiss_params(k.tcp_host, k.tcp_port, k, k.default_port))
        if path.startswith("/api/admin/sa818"):
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return await self._sa818(req, path)
        if path == "/api/admin/kiss/test" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return await self._test_kiss(req)
        if path == "/api/admin/beacon/preview" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            packet = build_beacon_packet(self._cfg.node, self._cfg.beacon)
            return HTTPResponse.json({
                "source": packet.source,
                "destination": packet.destination,
                "path": list(packet.path),
                "info": packet.info,
            })
        if path == "/api/admin/beacon/send" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            safety = self._transmit_safety_response(req)
            if safety is not None:
                return safety
            if self._beacon is None:
                return HTTPResponse.json({"error": "beacon service is not available"}, status=503)
            result = await self._beacon.send_once()
            return HTTPResponse.json(result, status=200 if result["ok"] else 502)
        if path in ("/api/admin/weather/check", "/api/admin/weather/send",
                    "/api/admin/telemetry/preview", "/api/admin/telemetry/send") and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            service = self._weather if "/weather/" in path else self._telemetry
            if service is None:
                return HTTPResponse.json({"error": "service is not running"}, status=503)
            if path.endswith("/check"):
                result = await service.check_provider()
            elif path.endswith("/preview"):
                result = {"ok": True, **service.preview()}
            else:
                result = await service.send_now()
            return HTTPResponse.json(result, status=200 if result.get("ok") else 502)
        if path in ("/api/admin/weather/test/preview", "/api/admin/weather/test/send") and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            if self._weather is None:
                return HTTPResponse.json({"error": "weather service is not running"}, status=503)
            try:
                body = json.loads(req.body.decode() or "{}")
                case = body.get("case", "complete")
                packet = self._weather.test_packet(case)
            except (ValueError, AttributeError, TypeError) as exc:
                return HTTPResponse.json({"error": str(exc)}, status=400)
            except WeatherError as exc:
                return HTTPResponse.json({"error": str(exc)}, status=400)
            if path.endswith("/preview"):
                return HTTPResponse.json({"ok": True, "packet": self._weather.test_packet_dict(packet)})
            safety = self._transmit_safety_response(req)
            if safety is not None:
                return safety
            result = await self._weather.send_test_packet(case)
            return HTTPResponse.json(result, status=200 if result["ok"] else 502)
        if path == "/api/admin/telemetry/catalog" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json(metric_catalog())
        if path == "/api/admin/inject/samples" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json({"samples": _INJECT_SAMPLES})
        if path == "/api/admin/inject" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._inject_packet(req)
        if path == "/api/admin/inspect" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._inspect_packet(req)
        if path == "/api/admin/policy/simulate" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._simulate_policy(req)
        if path == "/api/admin/profile/micro-node" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._apply_micro_node_profile()
        if path == "/api/admin/upgrade/status" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            # git ls-remote reaches GitHub: keep it off the event loop (KISS/RF).
            return HTTPResponse.json(await asyncio.to_thread(self._upgrade_status))
        if path == "/api/admin/upgrade/request" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return await self._queue_upgrade(req)
        if path == "/api/admin/restart" and req.method == "POST":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return self._restart()
        if path == "/api/admin/status" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json(self._status())
        if path == "/api/admin/stations" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json({"stations": self._heard.stations()})
        if path == "/api/admin/packets" and req.method == "GET":
            if not await self._authorized(req):
                return HTTPResponse.json({"error": "Unauthorized"}, status=401)
            return HTTPResponse.json({"packets": self._heard.packets()})
        return None

    async def _login(self, req: HTTPRequest) -> HTTPResponse:
        password_auth = bool(self._cfg.web.admin_password_hash or self._cfg.users)
        if not password_auth and not self._cfg.web.admin_token:
            return HTTPResponse.json(
                {"error": "admin credentials are not configured"},
                status=503,
            )
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")

        if password_auth:
            try:
                username = normalize_callsign(
                    str(body.get("username", body.get("call", ""))),
                    allow_pseudo=True,
                )
            except ValueError:
                return HTTPResponse.json({"error": "Invalid credentials"}, status=401)
            password = str(body.get("password", ""))
            password_hash = self._password_hash_for_user(username)
            if not password_hash or not verify_password(password, password_hash):
                return HTTPResponse.json({"error": "Invalid credentials"}, status=401)
        elif body.get("token") != self._cfg.web.admin_token:
            return HTTPResponse.json({"error": "Unauthorized"}, status=401)

        sess = await self._sessions.create(username if password_auth else self._cfg.web.admin_user)
        resp = HTTPResponse.json({
            "ok": True,
            "token": sess.token,
            "username": sess.username,
            "expires_at": int(sess.expires_at),
        })
        resp.headers["set-cookie"] = (
            f"pr_session={sess.token}; Path=/; HttpOnly; SameSite=Strict; "
            f"Max-Age={int(sess.expires_at - time.time())}"
        )
        return resp

    async def _logout(self, req: HTTPRequest) -> HTTPResponse:
        token = req.bearer_token() or req.cookie("pr_session")
        if token:
            await self._sessions.revoke(token)
        resp = HTTPResponse.json({"ok": True})
        resp.headers["set-cookie"] = "pr_session=; Path=/; Max-Age=0"
        return resp

    def _change_password(self, req: HTTPRequest, username: str) -> HTTPResponse:
        username = username.upper()
        current_hash = self._password_hash_for_user(username)
        if not current_hash:
            return HTTPResponse.json(
                {"error": "password authentication is not configured"},
                status=503,
            )
        if self._config_path is None:
            return HTTPResponse.json(
                {"error": "config path is not available"},
                status=503,
            )
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        current_password = str(body.get("current_password", ""))
        new_password = str(body.get("new_password", ""))
        if not verify_password(current_password, current_hash):
            return HTTPResponse.json({"error": "Invalid current password"}, status=401)
        if len(new_password) < 8:
            return HTTPResponse.bad_request("new password must be at least 8 characters")

        new_hash = hash_password(new_password)
        self._cfg.users[username] = new_hash
        if username == self._cfg.web.admin_user.upper():
            self._cfg.web.admin_password_hash = new_hash
            update_admin_password_hash(self._config_path, new_hash)
        save_config(self._config_path, self._cfg)
        return HTTPResponse.json({"ok": True})

    def _users(self) -> list[dict[str, str]]:
        users = self._cfg.users or {
            self._cfg.web.admin_user.upper(): self._cfg.web.admin_password_hash
        }
        return [{"username": username} for username in sorted(users)]

    def _create_user(self, req: HTTPRequest) -> HTTPResponse:
        if self._config_path is None:
            return HTTPResponse.json({"error": "config path is not available"}, status=503)
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        try:
            username = normalize_callsign(str(body.get("username", "")), allow_pseudo=True)
        except ValueError:
            return HTTPResponse.bad_request("valid callsign is required")
        password = str(body.get("password", ""))
        if not username:
            return HTTPResponse.bad_request("username is required")
        if len(password) < 8:
            return HTTPResponse.bad_request("password must be at least 8 characters")
        self._cfg.users[username] = hash_password(password)
        if username == self._cfg.web.admin_user.upper():
            self._cfg.web.admin_password_hash = self._cfg.users[username]
        save_config(self._config_path, self._cfg)
        return HTTPResponse.json({"ok": True, "users": self._users()})

    def _delete_user(self, username: str) -> HTTPResponse:
        if self._config_path is None:
            return HTTPResponse.json({"error": "config path is not available"}, status=503)
        username = username.strip().upper()
        users = self._cfg.users
        if username not in users:
            return HTTPResponse.not_found("user not found")
        if len(users) <= 1:
            return HTTPResponse.bad_request("cannot delete the last user")
        del users[username]
        save_config(self._config_path, self._cfg)
        return HTTPResponse.json({"ok": True, "users": self._users()})

    def _save_config(self, req: HTTPRequest) -> HTTPResponse:
        if self._config_path is None:
            return HTTPResponse.json(
                {"error": "config path is not available"},
                status=503,
            )
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        config = body.get("config", body)
        if not isinstance(config, dict):
            return HTTPResponse.bad_request("config must be an object")
        try:
            update_config_from_dict(self._cfg, config)
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        save_config(self._config_path, self._cfg)
        if hasattr(self._heard, "history_days"):
            self._heard.history_days = self._cfg.web.history_days   # applies at the next hourly prune
        return HTTPResponse.json({"ok": True, "config": config_to_dict(self._cfg)})

    def _grid_from_latlon(self, req: HTTPRequest) -> HTTPResponse:
        try:
            latitude = float(req.query_params.get("lat", self._cfg.node.latitude))
            longitude = float(req.query_params.get("lon", self._cfg.node.longitude))
            grid = grid_from_latlon(latitude, longitude)
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        return HTTPResponse.json({"grid": grid, "latitude": latitude, "longitude": longitude})

    def _grid_to_latlon(self, req: HTTPRequest) -> HTTPResponse:
        try:
            grid = str(req.query_params.get("grid", self._cfg.node.locator))
            latitude, longitude = latlon_from_grid(grid)
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        return HTTPResponse.json({"grid": grid.strip().upper(), "latitude": latitude, "longitude": longitude})

    async def _test_aprs_is(self, req: HTTPRequest) -> HTTPResponse:
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        cfg_data = body.get("aprs_is")
        if isinstance(cfg_data, dict):
            original = {
                "server": self._cfg.aprs_is.server,
                "port": self._cfg.aprs_is.port,
                "passcode": self._cfg.aprs_is.passcode,
                "filter": self._cfg.aprs_is.filter,
            }
            update_config_from_dict(self._cfg, {"aprs_is": cfg_data})
            result = await test_aprs_is_connection(
                self._cfg.aprs_is,
                login_call=str(body.get("call", self._cfg.node.call)),
            )
            update_config_from_dict(self._cfg, {"aprs_is": original})
            return HTTPResponse.json(result, status=200 if result["ok"] else 502)
        result = await test_aprs_is_connection(self._cfg.aprs_is, login_call=self._cfg.node.call)
        return HTTPResponse.json(result, status=200 if result["ok"] else 502)

    def _aprs_is_passcode(self, req: HTTPRequest, *, call: str | None = None) -> HTTPResponse:
        try:
            normalized = normalize_callsign(call or req.query_params.get("call", self._cfg.node.call))
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        return HTTPResponse.json({"call": normalized, "passcode": aprs_is_passcode(normalized)})

    def _setup_aprs_is_receive_only(self, req: HTTPRequest) -> HTTPResponse:
        if self._config_path is None:
            return HTTPResponse.json({"error": "config path is not available"}, status=503)
        try:
            body = json.loads(req.body.decode() or "{}")
            radius = int(body.get("radius", 100) or 100)
            server = str(body.get("server", self._cfg.aprs_is.server)).strip()
            port = int(body.get("port", self._cfg.aprs_is.port) or self._cfg.aprs_is.port)
            call = normalize_callsign(str(body.get("call", self._cfg.node.call)))
        except (ValueError, TypeError) as exc:
            return HTTPResponse.bad_request(str(exc))
        if not self._cfg.node.latitude or not self._cfg.node.longitude:
            return HTTPResponse.bad_request("node latitude/longitude are required")
        if radius <= 0:
            return HTTPResponse.bad_request("radius must be positive")
        self._cfg.node.call = call
        self._cfg.aprs_is.enabled = True
        self._cfg.aprs_is.server = server or "rotate.aprs2.net"
        self._cfg.aprs_is.port = port
        self._cfg.aprs_is.passcode = str(aprs_is_passcode(call))
        self._cfg.aprs_is.filter = (
            f"r/{self._cfg.node.latitude:.5f}/{self._cfg.node.longitude:.5f}/{radius}"
        )
        # Upload-only igate: send what the radio hears up to APRS-IS, gate nothing back
        # to RF. Uploading never transmits, so the transmit setting is left as it is.
        self._cfg.aprs_is.rf_to_is = True
        self._cfg.aprs_is.is_to_rf_messages = False
        self._cfg.aprs_is.is_to_rf_non_messages = False
        save_config(self._config_path, self._cfg)
        return HTTPResponse.json({
            "ok": True,
            "config": config_to_dict(self._cfg),
            "restart_required": True,
        })

    async def _sa818(self, req: HTTPRequest, path: str) -> HTTPResponse:
        """SA818 radio page: saved settings, read the radio, program it."""
        from .. import sa818

        if path == "/api/admin/sa818" and req.method == "GET":
            return HTTPResponse.json(await asyncio.to_thread(sa818.report))
        if path == "/api/admin/sa818/query" and req.method == "POST":
            return HTTPResponse.json(await asyncio.to_thread(sa818.console_query))
        if path == "/api/admin/sa818/program" and req.method == "POST":
            try:
                body = json.loads(req.body or b"{}")
            except ValueError:
                return HTTPResponse.json({"ok": False, "error": "Bad request."}, status=400)
            if not isinstance(body, dict):
                return HTTPResponse.json({"ok": False, "error": "Bad request."}, status=400)
            result = await asyncio.to_thread(sa818.console_program, body)
            if result.get("ok"):
                c = result["config"]
                LOG.info("SA818 programmed: rx %s tx %s tones %s/%s squelch %s %s",
                         c["RX"], c["TX"], c["TX_TONE"], c["RX_TONE"], c["SQUELCH"], c["BW"])
            return HTTPResponse.json(result)
        return HTTPResponse.json({"error": "Not found"}, status=404)

    async def _direwolf_report(self) -> dict[str, Any]:
        k = self._cfg.kiss
        reach = await probe_kiss(k.tcp_host, k.tcp_port) if k.transport == "tcp" else {"ok": False, "off": True}
        return direwolf_report(
            kiss_cfg=k, host=k.tcp_host, port=k.tcp_port, conf_path=k.direwolf_conf,
            node_call=self._cfg.node.call, reachable=reach,
            app_beacons=self._cfg.beacon.enabled, app_digipeats=self._cfg.digipeater.enabled,
            app_igate=self._cfg.aprs_is.enabled and bool(getattr(self._cfg.aprs_is, "rf_to_is", False)),
            app_name="pyAPRS",
        )

    async def _test_kiss(self, req: HTTPRequest) -> HTTPResponse:
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        cfg_data = body.get("kiss")
        if isinstance(cfg_data, dict):
            original = {
                "transport": self._cfg.kiss.transport,
                "tcp_host": self._cfg.kiss.tcp_host,
                "tcp_port": self._cfg.kiss.tcp_port,
                "default_port": self._cfg.kiss.default_port,
            }
            update_config_from_dict(self._cfg, {"kiss": cfg_data})
            result = await test_kiss_tcp_connection(self._cfg.kiss)
            update_config_from_dict(self._cfg, {"kiss": original})
            return HTTPResponse.json(result, status=200 if result["ok"] else 502)
        result = await test_kiss_tcp_connection(self._cfg.kiss)
        return HTTPResponse.json(result, status=200 if result["ok"] else 502)

    async def _authorized(self, req: HTTPRequest) -> bool:
        if await self._session(req):
            return True
        if self._cfg.web.admin_password_hash:
            return False
        return bool(self._cfg.web.admin_token and req.bearer_token() == self._cfg.web.admin_token)

    async def _session(self, req: HTTPRequest):
        return await self._sessions.get_from_request(req)

    def _password_hash_for_user(self, username: str) -> str:
        username = username.upper()
        if self._cfg.users:
            return self._cfg.users.get(username, "")
        if username == self._cfg.web.admin_user.upper():
            return self._cfg.web.admin_password_hash
        return ""

    def _status(self) -> dict:
        return {
            **self._public_status(),
            "version": __version__,
        }

    def _activity(self) -> dict:
        return {
            **self._public_status(),
            "packets": self._heard.packets(limit=50),
            "messages": self._heard.messages(limit=50),
            "aprs_is_messages": self._heard.messages(limit=50, channel="aprs-is"),
            "stations": self._heard.stations(limit=100),
            "map_stations": self._heard.map_stations(limit=100),
            "stats": self._heard.activity_stats(
                **self._node_position(),
            ),
            "beacon_interval_seconds": self._cfg.beacon.interval_seconds,
            "weather": self._public_weather(),
            "started_at": self._started_at,
            "version": __version__,
        }

    def _public_weather(self) -> dict:
        if self._weather is None or not self._cfg.weather.enabled:
            return {"enabled": False}
        status = self._weather.status()
        return {key: status.get(key) for key in (
            "enabled", "provider", "observation", "last_rf_at", "last_aprs_is_at", "last_error")}

    def _node_position(self) -> dict:
        lat, lon = self._cfg.node.latitude, self._cfg.node.longitude
        if not lat and not lon:
            return {"node_lat": None, "node_lon": None}
        return {"node_lat": lat, "node_lon": lon}

    def _public_status(self) -> dict:
        receiver = self._receiver.status() if self._receiver else {
            "enabled": False,
            "running": False,
            "connected": False,
            "frames_received": 0,
            "packets_received": 0,
            "decode_errors": 0,
            "reconnects": 0,
            "last_error": "",
            "last_connected_at": "",
            "last_frame_at": "",
        }
        heard = self._heard.summary()
        beacon = self._beacon.status() if self._beacon else {
            "enabled": self._cfg.beacon.enabled,
            "running": False,
            "connected": False,
            "frames_received": 0,
            "packets_received": 0,
            "decode_errors": 0,
            "reconnects": 0,
            "last_error": "",
            "last_connected_at": "",
            "last_frame_at": "",
        }
        aprs_is = self._aprs_is.status() if self._aprs_is else {
            "enabled": self._cfg.aprs_is.enabled,
            "running": False,
            "connected": False,
            "frames_received": 0,
            "packets_received": 0,
            "decode_errors": 0,
            "reconnects": 0,
            "last_error": "",
            "last_connected_at": "",
            "last_frame_at": "",
        }
        return {
            "node": {
                "call": self._cfg.node.call,
                "name": self._cfg.node.name,
                "locator": self._cfg.node.locator,
                "latitude": self._cfg.node.latitude,
                "longitude": self._cfg.node.longitude,
            },
            "kiss": {
                "transport": self._cfg.kiss.transport,
                "tcp_host": self._cfg.kiss.tcp_host,
                "tcp_port": self._cfg.kiss.tcp_port,
                "default_port": self._cfg.kiss.default_port,
            },
            "aprs": {
                "runtime": "running" if receiver["running"] else "idle",
                "receive": "connected" if receiver["connected"] else (
                    "enabled" if receiver["enabled"] else "disabled"
                ),
                "aprs_is": "connected" if aprs_is["connected"] else (
                    "enabled" if aprs_is["enabled"] else "disabled"
                ),
                "aprs_is_filter": self._cfg.aprs_is.filter,
                "receiver": receiver,
                "aprs_is_receiver": aprs_is,
                "beacon": beacon,
                "safety": {
                    "rf_transmit_enabled": self._cfg.safety.rf_transmit_enabled,
                },
                "heard": heard,
            },
            "subsystems": {
                "weather": self._weather.status() if self._weather else {
                    "enabled": self._cfg.weather.enabled,
                    "source": self._cfg.weather.source,
                    "provider": WEATHER_PROVIDERS.get(self._cfg.weather.source, ""),
                    "runtime": "not running",
                    "observation": None,
                    "last_error": "",
                },
                "digipeater": {
                    "enabled": self._cfg.digipeater.enabled,
                    "alias": self._cfg.digipeater.alias,
                    "wide1_1": self._cfg.digipeater.wide1_1,
                    "widen_n": self._cfg.digipeater.widen_n,
                    "rf_transmit_blocked": not self._cfg.safety.rf_transmit_enabled,
                },
                "telemetry": self._telemetry.status() if self._telemetry else {
                    "enabled": self._cfg.telemetry.enabled,
                    "interval_seconds": self._cfg.telemetry.interval_seconds,
                    "runtime": "not running",
                },
                "remote": {
                    "kiss_tcp_output_enabled": self._cfg.remote.kiss_tcp_output_enabled,
                    "kiss_tcp_output_port": self._cfg.remote.kiss_tcp_output_port,
                    "telnet_monitor_enabled": self._cfg.remote.telnet_monitor_enabled,
                    "telnet_monitor_port": self._cfg.remote.telnet_monitor_port,
                    "runtime": "configured only",
                },
            },
        }

    def _upgrade_status(self) -> dict[str, Any]:
        source = source_repo_root(self._repo_root)
        return {
            "status": read_upgrade_status(self._upgrade_paths.status_path),
            "availability": detect_upgrade_availability(source, __version__),
            "source_repo_root": str(source),
            "log_path": str(self._upgrade_paths.log_path),
            "service_unit": "pyaprs-upgrade.service",
            "watch_unit": "pyaprs-upgrade.path",
        }

    async def _queue_upgrade(self, req: HTTPRequest) -> HTTPResponse:
        if read_upgrade_status(self._upgrade_paths.status_path).get("state") == "running":
            return HTTPResponse.json({"error": "an upgrade is already running"}, status=409)
        sess = await self._session(req)
        requested_by = sess.username.upper() if sess else "SYSOP"
        request = queue_upgrade_request(
            self._upgrade_paths.request_path,
            requested_by=requested_by,
            current_version=__version__,
            source_repo_root=str(source_repo_root(self._repo_root)),
        )
        LOG.warning("upgrade: %s queued a software upgrade from %s", requested_by, __version__)
        return HTTPResponse.json({"ok": True, "queued": True, "request": request})

    def _restart(self) -> HTTPResponse:
        if os.environ.get("PYAPRS_ALLOW_SELF_RESTART", "0") != "1":
            return HTTPResponse.json(
                {"error": "service restart is not enabled"},
                status=503,
            )
        os.kill(os.getpid(), signal.SIGTERM)
        return HTTPResponse.json({"ok": True})

    def _apply_micro_node_profile(self) -> HTTPResponse:
        if self._config_path is None:
            return HTTPResponse.json({"error": "config path is not available"}, status=503)
        self._cfg.profile.name = "micro-node"
        self._cfg.kiss.transport = "tcp"
        self._cfg.kiss.tcp_host = "127.0.0.1"
        self._cfg.kiss.tcp_port = 8001
        self._cfg.kiss.default_port = 0
        self._cfg.beacon.enabled = False
        self._cfg.beacon.interval_seconds = 1800
        self._cfg.beacon.path = "WIDE1-1"
        self._cfg.beacon.include_position = True
        self._cfg.digipeater.enabled = False
        self._cfg.digipeater.wide1_1 = False
        self._cfg.digipeater.widen_n = False
        self._cfg.aprs_is.enabled = False
        self._cfg.aprs_is.rf_to_is = False
        self._cfg.aprs_is.is_to_rf_messages = False
        self._cfg.aprs_is.is_to_rf_non_messages = False
        self._cfg.safety.rf_transmit_enabled = False
        save_config(self._config_path, self._cfg)
        return HTTPResponse.json({"ok": True, "config": config_to_dict(self._cfg)})

    def _transmit_safety_response(self, req: HTTPRequest) -> HTTPResponse | None:
        # The "RF transmit enabled" setting is the one transmit switch; no typed confirmation.
        if not self._cfg.safety.rf_transmit_enabled:
            return HTTPResponse.json({"error": "RF transmit is turned off (Config: RF transmit enabled)"}, status=403)
        return None

    def _inject_packet(self, req: HTTPRequest) -> HTTPResponse:
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        line = str(body.get("line", ""))
        sample = str(body.get("sample", ""))
        if sample:
            line = _INJECT_SAMPLES.get(sample, "")
        if not line:
            source = str(body.get("source", "TEST-7"))
            destination = str(body.get("destination", "APRS"))
            path = ",".join(str(item) for item in body.get("path", []) if item)
            info = str(body.get("info", ""))
            if not info:
                return HTTPResponse.bad_request("line, sample, or info is required")
            line = f"{source}>{destination}{',' + path if path else ''}:{info}"
        try:
            packet = parse_aprs_is_line(line)
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        if packet is None:
            return HTTPResponse.bad_request("packet could not be parsed")
        self._heard.record(packet, channel="injected")
        return HTTPResponse.json({
            "ok": True,
            "packet": self._heard.packets(limit=1)[0],
            "summary": self._heard.summary(),
        })

    def _inspect_packet(self, req: HTTPRequest) -> HTTPResponse:
        parsed = self._packet_from_body(req)
        if isinstance(parsed, HTTPResponse):
            return parsed
        packet = parsed
        return HTTPResponse.json({
            "ok": True,
            "packet": {
                "source": packet.source,
                "destination": packet.destination,
                "path": list(packet.path),
                "info": packet.info,
                "type_code": packet.type_code,
                "category": packet.category,
                "addressee": packet.addressee,
                "text": packet.text,
                "message_kind": packet.message_kind,
                "message_id": packet.message_id,
                "object_name": packet.object_name,
                "object_alive": packet.object_alive,
                "item_name": packet.item_name,
                "item_alive": packet.item_alive,
                "latitude": packet.latitude,
                "longitude": packet.longitude,
                "symbol_table": packet.symbol_table,
                "symbol_code": packet.symbol_code,
                "course": packet.course,
                "speed": packet.speed,
                "altitude_ft": packet.altitude_ft,
                "phg": packet.phg,
                "range_miles": packet.range_miles,
                "comment": packet.comment,
                "weather": packet.weather,
            },
        })

    def _simulate_policy(self, req: HTTPRequest) -> HTTPResponse:
        parsed = self._packet_from_body(req)
        if isinstance(parsed, HTTPResponse):
            return parsed
        packet = parsed
        digipeater = DigipeaterPolicy(self._cfg.digipeater, self._cfg.node.call).evaluate(packet)
        return HTTPResponse.json({
            "ok": True,
            "digipeater": {
                "allow": digipeater.allow,
                "reason": digipeater.reason,
                "path": list(digipeater.path),
                "rf_transmit_blocked": not self._cfg.safety.rf_transmit_enabled,
            },
            "igate": {
                "rf_to_is": bool(self._cfg.aprs_is.enabled and self._cfg.aprs_is.rf_to_is),
                "is_to_rf_messages": bool(
                    self._cfg.safety.rf_transmit_enabled
                    and self._cfg.aprs_is.enabled
                    and self._cfg.aprs_is.is_to_rf_messages
                    and packet.category == "message"
                ),
                "is_to_rf_non_messages": bool(
                    self._cfg.safety.rf_transmit_enabled
                    and self._cfg.aprs_is.enabled
                    and self._cfg.aprs_is.is_to_rf_non_messages
                    and packet.category != "message"
                ),
            },
        })

    def _packet_from_body(self, req: HTTPRequest):
        try:
            body = json.loads(req.body.decode() or "{}")
        except json.JSONDecodeError:
            return HTTPResponse.bad_request("invalid JSON")
        line = str(body.get("line", ""))
        packet_hex = str(body.get("ax25_hex", ""))
        sample = str(body.get("sample", ""))
        if sample:
            line = _INJECT_SAMPLES.get(sample, "")
        try:
            if packet_hex:
                frame = AX25Frame.decode(bytes.fromhex(packet_hex))
                packet = parse_ax25_ui(frame)
                if packet is None:
                    return HTTPResponse.bad_request("AX.25 frame is not APRS UI text")
                return packet
            if line:
                packet = parse_aprs_is_line(line)
                if packet is None:
                    return HTTPResponse.bad_request("packet could not be parsed")
                return packet
        except ValueError as exc:
            return HTTPResponse.bad_request(str(exc))
        return HTTPResponse.bad_request("line, sample, or ax25_hex is required")
