"""APRS telemetry for the node itself (APRS 1.01 ch. 13).

Five analog channels and eight bits, each picked from METRICS / BITS in the
console. Every report is a ``T#nnn,a1,..,a5,bbbbbbbb`` packet; the PARM / UNIT /
EQNS / BITS definition messages (addressed to our own call) are sent with the
first report and then every DEFINITIONS_EVERY reports so aprs.fi and others can
label and scale the values. A status packet carries the pyAPRS version.

Analog values are sent as 0-255 integers (the form every decoder accepts) with
the scale in EQNS, so e.g. CPU temperature goes out as 2x degC and decodes back.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Callable

from . import __version__
from .packet import APRSOutboundPacket, _split_path

LOG = logging.getLogger(__name__)

MIN_INTERVAL = 600
DEFINITIONS_EVERY = 12


# --------------------------------------------------------------------------- host readers
def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def cpu_temp_c() -> float | None:
    raw = _read("/sys/class/thermal/thermal_zone0/temp")
    return None if raw is None else int(raw) / 1000


def _vcgencmd(*args: str) -> str | None:
    exe = shutil.which("vcgencmd")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *args], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def core_volts() -> float | None:
    out = _vcgencmd("measure_volts", "core")        # volt=1.2000V
    if not out or "=" not in out:
        return None
    try:
        return float(out.split("=", 1)[1].rstrip("V"))
    except ValueError:
        return None


def throttled_flags() -> int | None:
    out = _vcgencmd("get_throttled")                # throttled=0x50000
    if not out or "=" not in out:
        return None
    try:
        return int(out.split("=", 1)[1], 16)
    except ValueError:
        return None


def undervoltage_now() -> bool | None:
    """Unprivileged: the rpi_volt hwmon alarm; falls back to vcgencmd."""
    for hw in Path("/sys/class/hwmon").glob("hwmon*"):
        if _read(str(hw / "name")) == "rpi_volt":
            raw = _read(str(hw / "in0_lcrit_alarm"))
            if raw is not None:
                return raw == "1"
    flags = throttled_flags()
    return None if flags is None else bool(flags & 0x1)


def wifi_dbm() -> float | None:
    raw = _read("/proc/net/wireless")
    if not raw:
        return None
    for line in raw.splitlines()[2:]:
        parts = line.split()
        if len(parts) >= 4:
            try:
                return float(parts[3].rstrip("."))
            except ValueError:
                continue
    return None


def mem_used_pct() -> float | None:
    raw = _read("/proc/meminfo")
    if not raw:
        return None
    values = {}
    for line in raw.splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0]) if rest.split() else 0
    total, avail = values.get("MemTotal"), values.get("MemAvailable")
    return None if not total or avail is None else (total - avail) * 100 / total


def disk_used_pct() -> float | None:
    try:
        usage = shutil.disk_usage("/")
    except OSError:
        return None
    return usage.used * 100 / usage.total


def cpu_mhz() -> float | None:
    raw = _read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    return None if raw is None else int(raw) / 1000


def system_uptime_h() -> float | None:
    raw = _read("/proc/uptime")
    return None if raw is None else float(raw.split()[0]) / 3600


# --------------------------------------------------------------------------- metric table
@dataclass(frozen=True, slots=True)
class Metric:
    key: str
    label: str          # console text
    parm: str           # PARM name (short)
    unit: str           # UNIT text
    scale: float        # EQNS b: value = raw * scale + offset
    offset: float = 0.0


METRICS: dict[str, Metric] = {m.key: m for m in [
    Metric("cpu_temp", "CPU temperature (°C)", "CPU", "degC", 0.5),
    Metric("core_volts", "Core voltage, Raspberry Pi only (V)", "Vcore", "V", 0.01),
    Metric("load", "CPU load (1-min average)", "Load", "load", 0.01),
    Metric("mem_used", "Memory used (%)", "Mem", "%", 0.5),
    Metric("disk_used", "Disk used (%)", "Disk", "%", 0.5),
    Metric("cpu_mhz", "CPU clock (MHz)", "Clock", "MHz", 10),
    Metric("wifi_dbm", "Wi-Fi signal (dBm)", "WiFi", "dBm", 0.5, -127.5),
    Metric("system_uptime_h", "System uptime (hours, max 255)", "Up", "hrs", 1),
    Metric("rf_packets", "RF packets heard (this interval)", "RFpkt", "pkts", 1),
    Metric("rf_stations_1h", "RF stations heard (last hour)", "RFstn", "stns", 1),
    Metric("is_packets", "APRS-IS packets (this interval, /10)", "ISpkt", "pkts", 10),
    Metric("igate_uploads", "iGate RF→IS uploads (this interval)", "IGup", "pkts", 1),
    Metric("igate_gated", "iGate IS→RF messages (this interval)", "IGdn", "pkts", 1),
    Metric("decode_errors", "RF decode errors (this interval)", "Errs", "pkts", 1),
    Metric("temperature_f", "Outdoor temperature from weather (°F)", "Temp", "degF", 1, -100),
]}

BITS: dict[str, tuple[str, str]] = {   # key -> (console label, BITS/PARM name)
    "undervolt": ("Under-voltage now (Raspberry Pi)", "UV"),
    "undervolt_seen": ("Under-voltage since boot (Raspberry Pi)", "UVb"),
    "throttled": ("CPU throttled now (Raspberry Pi)", "Thr"),
    "igate": ("iGate uploading (RF→IS on)", "IG"),
    "kiss": ("Radio (Dire Wolf KISS) connected", "TNC"),
    "aprs_is": ("APRS-IS connected and verified", "IS"),
    "tx_enabled": ("RF transmit enabled", "TX"),
    "digi": ("Digipeater enabled", "Dig"),
    "beacon": ("Beacon enabled", "Bcn"),
    "weather_ok": ("Weather source OK", "WX"),
    "rf_heard_1h": ("RF heard in the last hour", "RF"),
}

def is_raspberry_pi() -> bool:
    return "Raspberry Pi" in (_read("/sys/firmware/devicetree/base/model") or "")


if is_raspberry_pi():
    DEFAULT_ANALOG = ["rf_packets", "rf_stations_1h", "igate_uploads", "cpu_temp", "core_volts"]
    DEFAULT_BITS = ["kiss", "aprs_is", "tx_enabled", "igate", "rf_heard_1h", "weather_ok",
                    "undervolt", "throttled"]
else:
    DEFAULT_ANALOG = ["rf_packets", "rf_stations_1h", "igate_uploads", "cpu_temp", "load"]
    DEFAULT_BITS = ["kiss", "aprs_is", "tx_enabled", "igate", "rf_heard_1h", "weather_ok",
                    "digi", "beacon"]

FILE_SOURCE = "file"
# APRS 1.01 PARM name length limits per slot: A1..A5, then B1..B8.
PARM_LIMITS = [7, 7, 6, 6, 5, 6, 5, 4, 4, 4, 3, 3, 3]
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass(slots=True)
class Channel:
    """One analog channel: a built-in metric or a number read from a file."""
    source: str = ""
    path: str = ""
    name: str = ""
    unit: str = ""
    multiply: float = 1.0     # file reading -> engineering value (e.g. 0.001 for mV -> V)
    scale: float = 1.0        # EQNS b: one count = this many units
    offset: float = 0.0       # EQNS c: value at count 0


@dataclass(slots=True)
class Bit:
    source: str = ""
    path: str = ""
    name: str = ""
    threshold: float = 0.0    # file input is "on" when the value is above this


def _num(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_channels(text: str) -> tuple[list[Channel], list[Bit]]:
    """Parse TelemetryConfig.channels (JSON); fill gaps with the defaults."""
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError:
        data = {}
    raw_analog = data.get("analog") if isinstance(data, dict) else None
    raw_bits = data.get("bits") if isinstance(data, dict) else None
    analog: list[Channel] = []
    for i in range(5):
        item = raw_analog[i] if isinstance(raw_analog, list) and i < len(raw_analog) else None
        if not isinstance(item, dict):
            item = {"source": DEFAULT_ANALOG[i]} if raw_analog is None else {}
        src = str(item.get("source", ""))
        if src not in METRICS and src != FILE_SOURCE:
            src = ""
        metric = METRICS.get(src)
        analog.append(Channel(
            source=src,
            path=str(item.get("path", "")),
            name=str(item.get("name") or (metric.parm if metric else ""))[:8],
            unit=str(item.get("unit") or (metric.unit if metric else ""))[:8],
            multiply=_num(item.get("multiply"), 1.0) or 1.0,
            scale=_num(item.get("scale"), metric.scale if metric else 1.0) or 1.0,
            offset=_num(item.get("offset"), metric.offset if metric else 0.0),
        ))
    bits: list[Bit] = []
    for i in range(8):
        item = raw_bits[i] if isinstance(raw_bits, list) and i < len(raw_bits) else None
        if not isinstance(item, dict):
            item = {"source": DEFAULT_BITS[i]} if raw_bits is None else {}
        src = str(item.get("source", ""))
        if src not in BITS and src != FILE_SOURCE:
            src = ""
        bits.append(Bit(
            source=src,
            path=str(item.get("path", "")),
            name=str(item.get("name") or (BITS[src][1] if src in BITS else ""))[:8],
            threshold=_num(item.get("threshold"), 0.0),
        ))
    return analog, bits


def read_number_file(path: str) -> float | None:
    """First number in a file; understands 1-wire w1_slave ("... t=23125")."""
    if not path or not path.startswith("/"):
        return None
    text = _read(path)
    if text is None:
        return None
    if "t=" in text:
        text = text.rsplit("t=", 1)[1]
    match = _NUMBER.search(text)
    return float(match.group(0)) if match else None


def encode_analog(channel: Channel, value: float | None) -> int:
    if not channel.source or value is None:
        return 0
    raw = round((value - channel.offset) / channel.scale)
    return max(0, min(255, int(raw)))


def _pad_call(call: str) -> str:
    return call.upper().ljust(9)[:9]


# --------------------------------------------------------------------------- service
class TelemetryService:
    def __init__(
        self,
        cfg: Any,
        transmitter: Any,
        igate: Any = None,
        context: Callable[[], dict[str, Any]] = dict,
        clock: Callable[[], float] = time.time,
        readers: dict[str, Callable[[], Any]] | None = None,
    ) -> None:
        self._cfg = cfg
        self._transmitter = transmitter
        self._igate = igate
        self._context = context
        self._clock = clock
        self._readers = readers if readers is not None else {
            "cpu_temp": cpu_temp_c, "core_volts": core_volts, "load": lambda: os.getloadavg()[0],
            "mem_used": mem_used_pct, "disk_used": disk_used_pct, "cpu_mhz": cpu_mhz,
            "wifi_dbm": wifi_dbm, "system_uptime_h": system_uptime_h,
            "undervolt": undervoltage_now, "throttled_flags": throttled_flags,
        }
        self._task: asyncio.Task | None = None
        self.frame_gap = 1.5   # seconds between RF frames so Dire Wolf keys up cleanly
        self._seq = 0
        self._reports = 0
        self._last_counters: dict[str, float] = {}
        self.last_sent_at: float | None = None
        self.last_error = ""
        self.last_packets: list[str] = []
        self.stats = {"sent_rf": 0, "sent_aprs_is": 0}

    # -- lifecycle
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="pyaprs-telemetry")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def interval(self) -> int:
        return max(MIN_INTERVAL, int(self._cfg.telemetry.interval_seconds or 0))

    async def _run(self) -> None:
        await asyncio.sleep(60)   # let receivers connect before the first report
        while True:
            if self._cfg.telemetry.enabled:
                try:
                    await self.send_now()
                except Exception:
                    LOG.exception("telemetry: send failed")
                await asyncio.sleep(self.interval())
            else:
                await asyncio.sleep(15)

    # -- channel setup
    def channels(self) -> tuple[list[Channel], list[Bit]]:
        return load_channels(self._cfg.telemetry.channels)

    # -- readings
    def readings(self, *, consume: bool = False) -> dict[str, Any]:
        """Current value of every metric and bit (None if unavailable on this host)."""
        ctx = self._context() or {}
        values: dict[str, Any] = {}
        for key in ("cpu_temp", "core_volts", "load", "mem_used", "disk_used", "cpu_mhz",
                    "wifi_dbm", "system_uptime_h"):
            try:
                values[key] = self._readers[key]()
            except Exception:
                values[key] = None
        # interval counters: difference from the previous report
        for key, total_key in (("rf_packets", "rf_packets_total"), ("is_packets", "is_packets_total"),
                               ("igate_uploads", "igate_uploads_total"),
                               ("igate_gated", "igate_gated_total"),
                               ("decode_errors", "decode_errors_total")):
            total = ctx.get(total_key)
            if total is None:
                values[key] = None
                continue
            previous = self._last_counters.get(key, total if not consume else 0)
            values[key] = max(0, total - previous) if key in self._last_counters else (0 if not consume else total)
            if consume:
                self._last_counters[key] = total
        values["rf_stations_1h"] = ctx.get("rf_stations_1h")
        values["temperature_f"] = ctx.get("temperature_f")

        try:
            flags = self._readers["throttled_flags"]()
        except Exception:
            flags = None
        try:
            uv = self._readers["undervolt"]()
        except Exception:
            uv = None
        bits = {
            "undervolt": uv,
            "undervolt_seen": None if flags is None else bool(flags & 0x10000),
            "throttled": None if flags is None else bool(flags & 0x4),
            "kiss": ctx.get("kiss"),
            "aprs_is": ctx.get("aprs_is"),
            "tx_enabled": bool(self._cfg.safety.rf_transmit_enabled),
            "digi": ctx.get("digi"),
            "igate": ctx.get("igate"),
            "beacon": bool(self._cfg.beacon.enabled),
            "weather_ok": ctx.get("weather_ok"),
            "rf_heard_1h": None if ctx.get("rf_stations_1h") is None else ctx["rf_stations_1h"] > 0,
        }
        return {"analog": values, "bits": bits}

    # -- packets
    def channel_values(self, readings: dict[str, Any]) -> tuple[list[float | None], list[bool | None]]:
        analog, bits = self.channels()
        values: list[float | None] = []
        for ch in analog:
            if ch.source == FILE_SOURCE:
                raw = read_number_file(ch.path)
                values.append(None if raw is None else raw * ch.multiply)
            else:
                values.append(readings["analog"].get(ch.source) if ch.source else None)
        states: list[bool | None] = []
        for bit in bits:
            if bit.source == FILE_SOURCE:
                raw = read_number_file(bit.path)
                states.append(None if raw is None else raw > bit.threshold)
            else:
                states.append(readings["bits"].get(bit.source) if bit.source else None)
        return values, states

    def build_infos(self, readings: dict[str, Any], *, definitions: bool) -> list[str]:
        call = self._cfg.node.call.upper()
        analog, bits = self.channels()
        values, states = self.channel_values(readings)
        counts = [encode_analog(ch, v) for ch, v in zip(analog, values)]
        bitstr = "".join("1" if st else "0" for st in states)
        infos = [f"T#{self._seq:03d},{','.join(f'{v:03d}' for v in counts)},{bitstr}"]
        if definitions:
            names = [ch.name if ch.source else "" for ch in analog]
            names += [b.name if b.source else "" for b in bits]
            names = [name.replace(",", "")[:limit] for name, limit in zip(names, PARM_LIMITS)]
            units = [ch.unit if ch.source else "" for ch in analog]
            units += ["on" if b.source else "" for b in bits]
            eqns = []
            for ch in analog:
                eqns += ["0", f"{ch.scale:g}", f"{ch.offset:g}"]
            to = _pad_call(call)
            title = (self._cfg.telemetry.title or "pyAPRS Node")[:23]
            infos += [
                f":{to}:PARM.{','.join(names).rstrip(',')}",
                f":{to}:UNIT.{','.join(units).rstrip(',')}",
                f":{to}:EQNS.{','.join(eqns)}",
                f":{to}:BITS.11111111,{title}",
            ]
        if self._cfg.telemetry.send_status:
            infos.append(f">pyAPRS v{__version__} up {self._uptime_text()}")
        return infos

    def _uptime_text(self) -> str:
        ctx_start = (self._context() or {}).get("started_at_epoch")
        seconds = int(self._clock() - ctx_start) if ctx_start else 0
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        return f"{days}d {hours}h" if days else f"{hours}h {rem // 60}m"

    def preview(self) -> dict[str, Any]:
        readings = self.readings(consume=False)
        analog, bits = self.channels()
        values, states = self.channel_values(readings)
        return {
            "analog": [{**asdict(ch), "value": v, "count": encode_analog(ch, v)}
                       for ch, v in zip(analog, values)],
            "bits": [{**asdict(b), "state": st} for b, st in zip(bits, states)],
            "packets": self.build_infos(readings, definitions=True),
        }

    async def send_now(self) -> dict[str, Any]:
        tm, node = self._cfg.telemetry, self._cfg.node
        definitions = self._reports % DEFINITIONS_EVERY == 0
        readings = self.readings(consume=True)
        infos = self.build_infos(readings, definitions=definitions)
        sent: list[str] = []
        errors: list[str] = []
        dest = self._cfg.beacon.destination.upper() or "APRS"
        if tm.send_rf and self._cfg.safety.rf_transmit_enabled:
            ok = True
            for info in infos:
                result = await self._transmitter.send(APRSOutboundPacket(
                    source=node.call.upper(), destination=dest, path=_split_path(tm.path), info=info))
                ok = ok and bool(result.get("ok"))
                if not result.get("ok"):
                    errors.append(f"RF: {result.get('error', 'send failed')}")
                    break
                await asyncio.sleep(self.frame_gap)
            if ok:
                sent.append("rf")
                self.stats["sent_rf"] += 1
        elif tm.send_rf:
            errors.append("RF transmit is disabled")
        if tm.send_aprs_is:
            if self._igate is not None and self._igate.can_send_is():
                for info in infos:
                    self._igate.send_is_line(f"{node.call.upper()}>{dest},TCPIP*:{info}")
                sent.append("aprs-is")
                self.stats["sent_aprs_is"] += 1
            else:
                errors.append("APRS-IS is not connected and verified")
        self._seq = (self._seq + 1) % 1000
        self._reports += 1
        self.last_sent_at = self._clock()
        self.last_packets = infos
        self.last_error = "; ".join(errors)
        return {"ok": bool(sent), "sent": sent, "packets": infos, "error": self.last_error}

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self._cfg.telemetry.enabled,
            "interval_seconds": self.interval(),
            "sequence": self._seq,
            "last_sent_at": self.last_sent_at,
            "last_packets": self.last_packets,
            "last_error": self.last_error,
            **self.stats,
        }


def metric_catalog() -> dict[str, Any]:
    return {
        "analog": [{"key": m.key, "label": m.label} for m in METRICS.values()],
        "bits": [{"key": k, "label": v[0]} for k, v in BITS.items()],
    }
