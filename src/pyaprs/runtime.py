"""Runtime APRS receive loops."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from . import __version__
from .aprs import parse_ax25_ui, parse_info
from .ax25.frame import AX25Frame
from .config import APRSISConfig, BeaconConfig, DigipeaterConfig, KissConfig, NodeConfig
from .packet import APRSOutboundPacket, build_position_beacon, build_status_packet
from .policy import DigipeaterPolicy
from .store import APRSHeardStore, iso_utc, utc_now
from .direwolf import describe_params, kiss_param_frames
from .transport.kiss import CMD_DATA, decode_stream, encode as encode_kiss

LOG = logging.getLogger(__name__)


@dataclass(slots=True)
class ReceiverStats:
    enabled: bool = False
    running: bool = False
    connected: bool = False
    frames_received: int = 0
    packets_received: int = 0
    decode_errors: int = 0
    reconnects: int = 0
    last_error: str = ""
    last_connected_at: datetime | None = None
    last_frame_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self.running,
            "connected": self.connected,
            "frames_received": self.frames_received,
            "packets_received": self.packets_received,
            "decode_errors": self.decode_errors,
            "reconnects": self.reconnects,
            "last_error": self.last_error,
            "last_connected_at": (
                iso_utc(self.last_connected_at) if self.last_connected_at else ""
            ),
            "last_frame_at": iso_utc(self.last_frame_at) if self.last_frame_at else "",
        }


class KissTCPReceiver:
    """Receive APRS packets from a TCP KISS endpoint such as Dire Wolf."""

    def __init__(
        self,
        cfg: KissConfig,
        store: APRSHeardStore,
        *,
        digipeater: DigipeaterConfig | None = None,
        node_call: str = "",
        reconnect_delay: float = 5.0,
        igate: Any = None,
    ) -> None:
        self._cfg = cfg
        self._store = store
        self.igate = igate
        self._reconnect_delay = reconnect_delay
        self._task: asyncio.Task | None = None
        self.stats = ReceiverStats(enabled=cfg.transport == "tcp")
        self.transmitter = KissTCPTransmitter(cfg)
        self._digipeater = (
            DigipeaterPolicy(digipeater, node_call) if digipeater and node_call else None
        )

    def start(self) -> None:
        if not self.stats.enabled or self._task is not None:
            return
        self.stats.running = True
        self._task = asyncio.create_task(self._run(), name="pyaprs-kiss-tcp")

    async def stop(self) -> None:
        self.stats.running = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None
            self.stats.connected = False

    def status(self) -> dict[str, Any]:
        return self.stats.to_dict()

    async def _run(self) -> None:
        while self.stats.running:
            try:
                await self._connect_once()
            except asyncio.CancelledError:
                raise
            except OSError as exc:
                self.stats.last_error = str(exc)
                LOG.warning(
                    "kiss tcp: unable to connect to %s:%d: %s",
                    self._cfg.tcp_host,
                    self._cfg.tcp_port,
                    exc,
                )
            except Exception as exc:
                self.stats.last_error = str(exc)
                LOG.exception("kiss tcp: receive loop failed")
            finally:
                self.stats.connected = False
            if self.stats.running:
                self.stats.reconnects += 1
                await asyncio.sleep(self._reconnect_delay)

    async def _connect_once(self) -> None:
        reader, writer = await asyncio.open_connection(
            self._cfg.tcp_host,
            self._cfg.tcp_port,
        )
        self.stats.connected = True
        self.stats.last_connected_at = utc_now()
        self.stats.last_error = ""
        LOG.info("kiss tcp: connected to %s:%d", self._cfg.tcp_host, self._cfg.tcp_port)
        params = kiss_param_frames(self._cfg, self._cfg.default_port)
        if params:
            writer.write(params)
            await writer.drain()
            LOG.info("kiss tcp: sent %s", describe_params(self._cfg))
        buf = bytearray()
        try:
            while self.stats.running:
                chunk = await reader.read(4096)
                if not chunk:
                    raise ConnectionError("connection closed")
                buf.extend(chunk)
                for port, cmd, data in decode_stream(buf):
                    self._handle_kiss_frame(port, cmd, data)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    def _handle_kiss_frame(self, port: int, cmd: int, data: bytes) -> None:
        if cmd != CMD_DATA:
            return
        if port != self._cfg.default_port:
            return
        self.stats.frames_received += 1
        self.stats.last_frame_at = utc_now()
        try:
            frame = AX25Frame.decode(data)
            packet = parse_ax25_ui(frame)
        except ValueError as exc:
            self.stats.decode_errors += 1
            self.stats.last_error = str(exc)
            LOG.debug("kiss tcp: bad AX.25 frame: %s", exc)
            return
        if packet is None:
            return
        self._store.record(packet, received_at=self.stats.last_frame_at, port=port)
        self.stats.packets_received += 1
        if self.igate is not None:
            try:
                self.igate.on_rf_frame(frame, packet)
            except Exception:
                LOG.exception("igate: RF packet handling failed")
        if self._digipeater is not None:
            decision = self._digipeater.evaluate(packet)
            if decision.allow:
                outbound = APRSOutboundPacket(
                    source=packet.source,
                    destination=packet.destination,
                    path=decision.path,
                    info=packet.info,
                )
                asyncio.create_task(self.transmitter.send(outbound))


class KissTCPTransmitter:
    """Send outbound AX.25 UI frames to a TCP KISS endpoint."""

    def __init__(self, cfg: KissConfig) -> None:
        self._cfg = cfg

    async def send(self, packet: APRSOutboundPacket) -> dict[str, Any]:
        if self._cfg.transport != "tcp":
            return {"ok": False, "error": "KISS TCP transport is disabled"}
        try:
            reader, writer = await asyncio.open_connection(
                self._cfg.tcp_host,
                self._cfg.tcp_port,
            )
            del reader
            writer.write(encode_kiss(packet.ax25_frame().encode(), port=self._cfg.default_port))
            await writer.drain()
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            return {"ok": True, "info": packet.info}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


class BeaconService:
    """Periodic APRS beacon sender. It stays idle unless beaconing is enabled."""

    def __init__(
        self,
        node: NodeConfig,
        beacon: BeaconConfig,
        transmitter: KissTCPTransmitter,
    ) -> None:
        self._node = node
        self._beacon = beacon
        self._transmitter = transmitter
        self._task: asyncio.Task | None = None
        self.stats = ReceiverStats(enabled=beacon.enabled)

    def start(self) -> None:
        if not self.stats.enabled or self._task is not None:
            return
        self.stats.running = True
        self._task = asyncio.create_task(self._run(), name="pyaprs-beacon")

    async def stop(self) -> None:
        self.stats.running = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None

    def status(self) -> dict[str, Any]:
        return self.stats.to_dict()

    async def send_once(self) -> dict[str, Any]:
        packet = build_beacon_packet(self._node, self._beacon)
        result = await self._transmitter.send(packet)
        self.stats.frames_received += 1
        if result["ok"]:
            self.stats.packets_received += 1
            self.stats.last_frame_at = utc_now()
            self.stats.last_error = ""
        else:
            self.stats.decode_errors += 1
            self.stats.last_error = str(result.get("error", "beacon failed"))
        return result

    async def _run(self) -> None:
        while self.stats.running:
            await self.send_once()
            await asyncio.sleep(max(30, self._beacon.interval_seconds))


def build_beacon_packet(node: NodeConfig, beacon: BeaconConfig) -> APRSOutboundPacket:
    if (
        beacon.include_position
        and node.latitude
        and node.longitude
    ):
        return build_position_beacon(
            source=node.call,
            destination=beacon.destination,
            path=beacon.path,
            latitude=node.latitude,
            longitude=node.longitude,
            symbol_table=beacon.symbol_table or "/",
            symbol_code=beacon.symbol_code or ">",
            comment=beacon.text.removeprefix(">"),
        )
    return build_status_packet(
        source=node.call,
        destination=beacon.destination,
        path=beacon.path,
        text=beacon.text,
    )


class APRSISReceiver:
    """Receive APRS-IS packets and feed them into the heard store."""

    def __init__(
        self,
        cfg: APRSISConfig,
        store: APRSHeardStore,
        *,
        login_call: str,
        reconnect_delay: float = 10.0,
        igate: Any = None,
    ) -> None:
        self._cfg = cfg
        self._store = store
        self.igate = igate
        self.verified = False
        self._login_call = login_call
        self._reconnect_delay = reconnect_delay
        self._task: asyncio.Task | None = None
        self.stats = ReceiverStats(enabled=cfg.enabled)

    def start(self) -> None:
        if not self.stats.enabled or self._task is not None:
            return
        self.stats.running = True
        self._task = asyncio.create_task(self._run(), name="pyaprs-aprs-is")

    async def stop(self) -> None:
        self.stats.running = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None
            self.stats.connected = False

    def status(self) -> dict[str, Any]:
        data = self.stats.to_dict()
        data["verified"] = self.verified
        if self.igate is not None:
            data["igate"] = self.igate.status()
        return data

    async def _run(self) -> None:
        while self.stats.running:
            try:
                await self._connect_once()
            except asyncio.CancelledError:
                raise
            except OSError as exc:
                self.stats.last_error = str(exc)
                LOG.warning(
                    "aprs-is: unable to connect to %s:%d: %s",
                    self._cfg.server,
                    self._cfg.port,
                    exc,
                )
            except Exception as exc:
                self.stats.last_error = str(exc)
                LOG.exception("aprs-is: receive loop failed")
            finally:
                self.stats.connected = False
            if self.stats.running:
                self.stats.reconnects += 1
                await asyncio.sleep(self._reconnect_delay)

    async def _connect_once(self) -> None:
        reader, writer = await asyncio.open_connection(self._cfg.server, self._cfg.port)
        self.stats.connected = True
        self.stats.last_connected_at = utc_now()
        self.stats.last_error = ""
        login = (
            f"user {self._login_call} pass {self._cfg.passcode or -1} "
            f"vers pyAPRS {__version__}"
        )
        if self._cfg.filter:
            login += f" filter {self._cfg.filter}"
        writer.write((login + "\r\n").encode())
        await writer.drain()
        self._writer = writer
        try:
            while self.stats.running:
                line = await reader.readline()
                if not line:
                    raise ConnectionError("connection closed")
                self._handle_line(line.decode("latin-1", errors="replace").strip())
        finally:
            self.verified = False
            if self.igate is not None:
                self.igate.attach_aprs_is(None)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    def _send_line(self, line: str) -> None:
        writer = getattr(self, "_writer", None)
        if writer is not None and not writer.is_closing():
            writer.write((line + "\r\n").encode("latin-1", errors="replace"))

    def _handle_line(self, line: str) -> None:
        if line.startswith("# logresp"):
            # "# logresp CALL verified, server ..." — only a verified login may upload.
            self.verified = " verified" in line and "unverified" not in line
            LOG.info("aprs-is: %s", line[2:])
            if self.igate is not None:
                self.igate.attach_aprs_is(self._send_line if self.verified else None)
            return
        if not line or line.startswith("#"):
            return
        self.stats.frames_received += 1
        self.stats.last_frame_at = utc_now()
        try:
            packet = parse_aprs_is_line(line)
        except ValueError as exc:
            self.stats.decode_errors += 1
            self.stats.last_error = str(exc)
            return
        if packet is None:
            return
        self._store.record(packet, received_at=self.stats.last_frame_at, channel="aprs-is")
        self.stats.packets_received += 1
        if self.igate is not None:
            try:
                self.igate.on_is_packet(packet)
            except Exception:
                LOG.exception("igate: APRS-IS packet handling failed")


def parse_aprs_is_line(line: str):
    head, sep, info = line.partition(":")
    if not sep:
        raise ValueError("missing APRS-IS info separator")
    source, sep, rest = head.partition(">")
    if not sep or not source:
        raise ValueError("missing APRS-IS source/destination")
    parts = rest.split(",")
    destination = parts[0] if parts else ""
    path = tuple(part for part in parts[1:] if part)
    return parse_info(
        source=source,
        destination=destination,
        path=path,
        info=info,
    )


def aprs_is_passcode(callsign: str) -> int:
    """Return the standard APRS-IS passcode for a callsign."""
    root = callsign.upper().split("-", 1)[0]
    code = 0x73E2
    i = 0
    while i < len(root):
        code ^= ord(root[i]) << 8
        if i + 1 < len(root):
            code ^= ord(root[i + 1])
        i += 2
    return code & 0x7FFF


async def test_aprs_is_connection(
    cfg: APRSISConfig,
    *,
    login_call: str,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Connect to APRS-IS, send a login line, and read the server banner."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(cfg.server, cfg.port),
            timeout=timeout,
        )
        login = (
            f"user {login_call} pass {cfg.passcode or -1} "
            f"vers pyAPRS {__version__}"
        )
        if cfg.filter:
            login += f" filter {cfg.filter}"
        writer.write((login + "\r\n").encode())
        await writer.drain()
        lines: list[str] = []
        deadline = asyncio.get_running_loop().time() + timeout
        while len(lines) < 3 and asyncio.get_running_loop().time() < deadline:
            remaining = max(0.1, deadline - asyncio.get_running_loop().time())
            line = await asyncio.wait_for(reader.readline(), timeout=remaining)
            if not line:
                break
            lines.append(line.decode("ascii", errors="replace").strip())
            if any("logresp" in item.lower() for item in lines):
                break
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return {"ok": True, "server": cfg.server, "port": cfg.port, "lines": lines}
    except Exception as exc:
        return {"ok": False, "server": cfg.server, "port": cfg.port, "error": str(exc)}


async def test_kiss_tcp_connection(
    cfg: KissConfig,
    *,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Open a KISS TCP socket and report whether the endpoint accepts connections."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(cfg.tcp_host, cfg.tcp_port),
            timeout=timeout,
        )
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return {
            "ok": True,
            "host": cfg.tcp_host,
            "port": cfg.tcp_port,
            "transport": cfg.transport,
        }
    except Exception as exc:
        return {
            "ok": False,
            "host": cfg.tcp_host,
            "port": cfg.tcp_port,
            "transport": cfg.transport,
            "error": str(exc),
        }
