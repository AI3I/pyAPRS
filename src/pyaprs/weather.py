"""Weather client: poll a cloud weather provider and report it as APRS weather.

pyAPRS does not talk to the weather station itself. The station uploads to its
cloud service as usual (Ambient Weather, Weather Underground, Ecowitt, Tempest,
Davis WeatherLink) and pyAPRS reads the latest observation from that service's
API, then sends a positioned APRS weather report on RF and/or to APRS-IS.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any, Callable
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from . import __version__
from .packet import APRSOutboundPacket, _format_lat, _format_lon, _split_path

LOG = logging.getLogger(__name__)

PROVIDERS = {
    "ambient": "Ambient Weather",
    "wunderground": "Weather Underground",
    "ecowitt": "Ecowitt",
    "tempest": "WeatherFlow Tempest",
    "weatherlink": "Davis WeatherLink",
}
MIN_INTERVAL = 300          # never poll a provider more often than this
MIN_RF_INTERVAL = 600       # APRS convention: fixed weather stations at most every 10 min on RF
MAX_AGE_SECONDS = 1800      # don't report an observation older than 30 min
HTTP_TIMEOUT = 15

INHG_TO_MB = 33.8639


@dataclass(slots=True)
class WeatherObservation:
    observed_at: datetime
    wind_direction: float | None = None   # degrees
    wind_speed_mph: float | None = None   # sustained
    wind_gust_mph: float | None = None
    temperature_f: float | None = None
    humidity: float | None = None         # percent
    pressure_mb: float | None = None      # sea-level / relative
    rain_1h_in: float | None = None
    rain_24h_in: float | None = None
    rain_midnight_in: float | None = None
    solar_wm2: float | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["observed_at"] = self.observed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return data


class WeatherError(Exception):
    pass


# --------------------------------------------------------------------------- helpers
def _num(value: Any) -> float | None:
    if value is None or value == "" or value == "--":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first(data: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _num(data.get(key))
        if value is not None:
            return value
    return None


def _from_epoch(value: Any) -> datetime | None:
    stamp = _num(value)
    if stamp is None:
        return None
    if stamp > 1e12:       # milliseconds
        stamp /= 1000
    return datetime.fromtimestamp(stamp, timezone.utc)


def _from_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _c_to_f(value: float | None) -> float | None:
    return None if value is None else value * 9 / 5 + 32


def _ms_to_mph(value: float | None) -> float | None:
    return None if value is None else value * 2.23694


def _mm_to_in(value: float | None) -> float | None:
    return None if value is None else value / 25.4


def _inhg_to_mb(value: float | None) -> float | None:
    return None if value is None else value * INHG_TO_MB


# --------------------------------------------------------------------------- parsers
def parse_ambient(payload: Any, device_mac: str = "") -> WeatherObservation:
    """Ambient Weather REST API: GET /v1/devices -> [{macAddress, lastData{...}}]."""
    if not isinstance(payload, list) or not payload:
        raise WeatherError("Ambient Weather returned no devices for these keys")
    device = payload[0]
    if device_mac:
        wanted = device_mac.replace(":", "").replace("-", "").upper()
        matches = [d for d in payload
                   if str(d.get("macAddress", "")).replace(":", "").replace("-", "").upper() == wanted]
        if not matches:
            raise WeatherError(f"no Ambient Weather device with MAC {device_mac}")
        device = matches[0]
    last = device.get("lastData") or {}
    observed = _from_epoch(last.get("dateutc"))
    if observed is None:
        raise WeatherError("Ambient Weather device has no recent data")
    return WeatherObservation(
        observed_at=observed,
        wind_direction=_first(last, "winddir", "winddir_avg2m"),
        wind_speed_mph=_first(last, "windspeedmph", "windspdmph_avg2m"),
        # maxdailygust is the day's peak, not the current gust: never report it as g.
        wind_gust_mph=_first(last, "windgustmph"),
        temperature_f=_first(last, "tempf"),
        humidity=_first(last, "humidity"),
        pressure_mb=_inhg_to_mb(_first(last, "baromrelin", "baromabsin")),
        rain_1h_in=_first(last, "hourlyrainin"),
        rain_24h_in=_first(last, "24hourrainin"),
        rain_midnight_in=_first(last, "dailyrainin"),
        solar_wm2=_first(last, "solarradiation"),
    )


def parse_wunderground(payload: Any) -> WeatherObservation:
    """Weather Underground PWS API: observations/current (units=e)."""
    observations = (payload or {}).get("observations") if isinstance(payload, dict) else None
    if not observations:
        raise WeatherError("Weather Underground returned no current observation")
    obs = observations[0]
    imperial = obs.get("imperial") or {}
    observed = _from_iso(obs.get("obsTimeUtc")) or _from_epoch(obs.get("epoch"))
    if observed is None:
        raise WeatherError("Weather Underground observation has no time")
    return WeatherObservation(
        observed_at=observed,
        wind_direction=_num(obs.get("winddir")),
        wind_speed_mph=_num(imperial.get("windSpeed")),
        wind_gust_mph=_num(imperial.get("windGust")),
        temperature_f=_num(imperial.get("temp")),
        humidity=_num(obs.get("humidity")),
        pressure_mb=_inhg_to_mb(_num(imperial.get("pressure"))),
        # WU gives a rain *rate*, not a last-hour total, so r is left out.
        rain_midnight_in=_num(imperial.get("precipTotal")),
        solar_wm2=_num(obs.get("solarRadiation")),
    )


def _ecowitt_value(data: dict[str, Any], *path: str) -> float | None:
    node: Any = data
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    if isinstance(node, dict):
        return _num(node.get("value"))
    return _num(node)


def _first_available(*values: float | None) -> float | None:
    return next((value for value in values if value is not None), None)


def parse_ecowitt(payload: Any) -> WeatherObservation:
    """Ecowitt API v3 device/real_time, requested in degF / inHg / mph / in."""
    if not isinstance(payload, dict) or payload.get("code") not in (0, "0"):
        msg = payload.get("msg") if isinstance(payload, dict) else "bad response"
        raise WeatherError(f"Ecowitt: {msg}")
    data = payload.get("data") or {}
    if not data:
        raise WeatherError("Ecowitt returned no data for this device")
    observed = _from_epoch(payload.get("time")) or datetime.now(timezone.utc)
    stamp = (((data.get("outdoor") or {}).get("temperature") or {}).get("time"))
    observed = _from_epoch(stamp) or observed
    rain = "rainfall" if "rainfall" in data else "rainfall_piezo"
    return WeatherObservation(
        observed_at=observed,
        wind_direction=_ecowitt_value(data, "wind", "wind_direction"),
        wind_speed_mph=_ecowitt_value(data, "wind", "wind_speed"),
        wind_gust_mph=_ecowitt_value(data, "wind", "wind_gust"),
        temperature_f=_ecowitt_value(data, "outdoor", "temperature"),
        humidity=_ecowitt_value(data, "outdoor", "humidity"),
        pressure_mb=_inhg_to_mb(_first_available(
            _ecowitt_value(data, "pressure", "relative"),
            _ecowitt_value(data, "pressure", "absolute"))),
        rain_1h_in=_first_available(_ecowitt_value(data, rain, "1_hour"),
                                    _ecowitt_value(data, rain, "hourly")),
        rain_24h_in=_ecowitt_value(data, rain, "24_hours"),
        rain_midnight_in=_ecowitt_value(data, rain, "daily"),
        solar_wm2=_ecowitt_value(data, "solar_and_uvi", "solar"),
    )


def parse_tempest(payload: Any) -> WeatherObservation:
    """WeatherFlow Tempest REST: observations/station/{id} (metric units)."""
    obs_list = (payload or {}).get("obs") if isinstance(payload, dict) else None
    if not obs_list:
        raise WeatherError("Tempest returned no observation for this station")
    obs = obs_list[0]
    observed = _from_epoch(obs.get("timestamp"))
    if observed is None:
        raise WeatherError("Tempest observation has no time")
    return WeatherObservation(
        observed_at=observed,
        wind_direction=_num(obs.get("wind_direction")),
        wind_speed_mph=_ms_to_mph(_num(obs.get("wind_avg"))),
        wind_gust_mph=_ms_to_mph(_num(obs.get("wind_gust"))),
        temperature_f=_c_to_f(_num(obs.get("air_temperature"))),
        humidity=_num(obs.get("relative_humidity")),
        pressure_mb=_first(obs, "sea_level_pressure", "station_pressure"),
        rain_1h_in=_mm_to_in(_num(obs.get("precip_accum_last_1hr"))),
        rain_24h_in=_mm_to_in(_num(obs.get("precip_accum_last_24hr"))),
        rain_midnight_in=_mm_to_in(_num(obs.get("precip_accum_local_day"))),
        solar_wm2=_num(obs.get("solar_radiation")),
    )


def parse_weatherlink(payload: Any) -> WeatherObservation:
    """Davis WeatherLink v2 current/{station-id}: merge every sensor's data block."""
    sensors = (payload or {}).get("sensors") if isinstance(payload, dict) else None
    if not sensors:
        raise WeatherError("WeatherLink returned no sensors for this station")
    merged: dict[str, Any] = {}
    for sensor in sensors:
        for block in sensor.get("data") or []:
            for key, value in block.items():
                if value is not None and key not in merged:
                    merged[key] = value
    observed = _from_epoch(merged.get("ts"))
    if observed is None:
        raise WeatherError("WeatherLink data has no time")
    return WeatherObservation(
        observed_at=observed,
        wind_direction=_first(merged, "wind_dir_last", "wind_dir_scalar_avg_last_10_min", "wind_dir"),
        wind_speed_mph=_first(merged, "wind_speed_avg_last_10_min", "wind_speed_last", "wind_speed"),
        wind_gust_mph=_first(merged, "wind_speed_hi_last_10_min", "wind_gust_10_min"),
        temperature_f=_first(merged, "temp", "temp_out"),
        humidity=_first(merged, "hum", "hum_out"),
        pressure_mb=_inhg_to_mb(_first(merged, "bar_sea_level", "bar")),
        rain_1h_in=_first(merged, "rainfall_last_60_min_in"),
        rain_24h_in=_first(merged, "rainfall_last_24_hr_in"),
        rain_midnight_in=_first(merged, "rainfall_daily_in", "rain_day_in"),
        solar_wm2=_first(merged, "solar_rad"),
    )


# --------------------------------------------------------------------------- fetching
def provider_request(cfg: Any) -> tuple[str, dict[str, str]]:
    """Build the provider URL and headers from WeatherConfig (no secrets logged)."""
    source = cfg.source
    if source == "ambient":
        if not (cfg.api_key and cfg.application_key):
            raise WeatherError("Ambient Weather needs an API key and an application key")
        query = urlencode({"apiKey": cfg.api_key, "applicationKey": cfg.application_key})
        return f"https://rt.ambientweather.net/v1/devices?{query}", {}
    if source == "wunderground":
        if not (cfg.api_key and cfg.station_id):
            raise WeatherError("Weather Underground needs a station ID and an API key")
        query = urlencode({"stationId": cfg.station_id, "format": "json", "units": "e",
                           "numericPrecision": "decimal", "apiKey": cfg.api_key})
        return f"https://api.weather.com/v2/pws/observations/current?{query}", {}
    if source == "ecowitt":
        if not (cfg.api_key and cfg.application_key and cfg.device_mac):
            raise WeatherError("Ecowitt needs an API key, an application key and the device MAC")
        query = urlencode({"application_key": cfg.application_key, "api_key": cfg.api_key,
                           "mac": cfg.device_mac, "call_back": "all", "temp_unitid": 2,
                           "pressure_unitid": 4, "wind_speed_unitid": 9, "rainfall_unitid": 13})
        return f"https://api.ecowitt.net/api/v3/device/real_time?{query}", {}
    if source == "tempest":
        if not (cfg.api_key and cfg.station_id):
            raise WeatherError("Tempest needs a station ID and an access token")
        query = urlencode({"token": cfg.api_key})
        return (f"https://swd.weatherflow.com/swd/rest/observations/station/"
                f"{quote(cfg.station_id)}?{query}"), {}
    if source == "weatherlink":
        if not (cfg.api_key and cfg.api_secret and cfg.station_id):
            raise WeatherError("WeatherLink needs an API key, an API secret and a station ID")
        query = urlencode({"api-key": cfg.api_key})
        return (f"https://api.weatherlink.com/v2/current/{quote(cfg.station_id)}?{query}",
                {"X-Api-Secret": cfg.api_secret})
    raise WeatherError(f"unknown weather source {source!r}")


def parse_provider(source: str, payload: Any, cfg: Any) -> WeatherObservation:
    if source == "ambient":
        return parse_ambient(payload, cfg.device_mac)
    if source == "wunderground":
        return parse_wunderground(payload)
    if source == "ecowitt":
        return parse_ecowitt(payload)
    if source == "tempest":
        return parse_tempest(payload)
    if source == "weatherlink":
        return parse_weatherlink(payload)
    raise WeatherError(f"unknown weather source {source!r}")


def _http_get_json(url: str, headers: dict[str, str]) -> Any:
    req = Request(url, headers={"User-Agent": f"pyAPRS/{__version__}", "Accept": "application/json",
                                **headers})
    try:
        with urlopen(req, timeout=HTTP_TIMEOUT) as resp:  # noqa: S310 - fixed https provider URLs
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # urllib raises several types; report without the URL (has keys)
        code = getattr(exc, "code", None)
        raise WeatherError(f"HTTP {code}" if code else type(exc).__name__ + f": {exc}") from None


async def fetch_observation(cfg: Any) -> WeatherObservation:
    url, headers = provider_request(cfg)
    payload = await asyncio.to_thread(_http_get_json, url, headers)
    return parse_provider(cfg.source, payload, cfg)


# --------------------------------------------------------------------------- APRS format
def _field(prefix: str, value: float | None, width: int) -> str:
    if value is None:
        return ""
    number = int(round(value))
    if number < 0:
        # The field is fixed-width (Kenwood radios decode by position): clamp, don't widen.
        return f"{prefix}-{min(abs(number), 10 ** (width - 1) - 1):0{width - 1}d}"
    return f"{prefix}{min(number, 10 ** width - 1):0{width}d}"


def weather_info(obs: WeatherObservation, latitude: float, longitude: float,
                 comment: str = "", *, rf: bool = False) -> str:
    """Positioned APRS weather report with timestamp (APRS 1.01 ch. 12).

    Every field of the complete report is sent, in the spec's order, with dots for unknown
    values (wind, gust, temp, rain 1 h, rain 24 h, rain since midnight, humidity, pressure).
    Kenwood radios (TM-D710, TH-D72/D74/D75) read these by position: when one is missing
    they stop decoding and show the rest of the packet as status text instead of their
    weather screen. Solar radiation (L/l) is APRS-IS only (rf=False), after pressure.
    """
    stamp = obs.observed_at.astimezone(timezone.utc).strftime("%d%H%Mz")
    wind_dir = "..." if obs.wind_direction is None else f"{int(round(obs.wind_direction)) % 360:03d}"
    wind_speed = "..." if obs.wind_speed_mph is None else f"{min(int(round(obs.wind_speed_mph)), 999):03d}"
    parts = [f"@{stamp}{_format_lat(latitude)}/{_format_lon(longitude)}_{wind_dir}/{wind_speed}"]
    parts.append(_field("g", obs.wind_gust_mph, 3) or "g...")
    parts.append(_field("t", obs.temperature_f, 3) or "t...")
    parts.append(_field("r", None if obs.rain_1h_in is None else obs.rain_1h_in * 100, 3) or "r...")
    parts.append(_field("p", None if obs.rain_24h_in is None else obs.rain_24h_in * 100, 3) or "p...")
    parts.append(_field("P", None if obs.rain_midnight_in is None else obs.rain_midnight_in * 100, 3) or "P...")
    if obs.humidity is not None:
        hum = int(round(obs.humidity))
        parts.append("h00" if hum >= 100 else f"h{max(hum, 1):02d}")
    else:
        parts.append("h..")
    parts.append(_field("b", None if obs.pressure_mb is None else obs.pressure_mb * 10, 5) or "b.....")
    if obs.solar_wm2 is not None and not rf:
        solar = int(round(obs.solar_wm2))
        parts.append(f"L{solar:03d}" if solar < 1000 else f"l{min(solar - 1000, 999):03d}")
    return "".join(parts) + comment


# --------------------------------------------------------------------------- service
class WeatherService:
    """Poll the configured provider and report weather. Reads its config live, so
    settings saved in the console take effect on the next poll without a restart."""

    def __init__(
        self,
        cfg: Any,                      # AppConfig
        transmitter: Any,              # KissTCPTransmitter
        igate: Any = None,             # IGate (for direct APRS-IS sends)
        clock: Callable[[], float] = time.time,
        fetch: Callable[[Any], Any] = fetch_observation,
    ) -> None:
        self._cfg = cfg
        self._transmitter = transmitter
        self._igate = igate
        self._clock = clock
        self._fetch = fetch
        self._task: asyncio.Task | None = None
        self.observation: WeatherObservation | None = None
        self.last_poll_at: float | None = None
        self.last_error = ""
        self.last_rf_at: float | None = None
        self.last_is_at: float | None = None
        self.last_info = ""
        self._last_sent_obs: datetime | None = None
        self.stats = {"polls": 0, "poll_errors": 0, "sent_rf": 0, "sent_aprs_is": 0, "skipped_stale": 0}

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="pyaprs-weather")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def _active(self) -> bool:
        wx = self._cfg.weather
        return bool(wx.enabled and wx.source in PROVIDERS)

    def interval(self) -> int:
        return max(MIN_INTERVAL, int(self._cfg.weather.interval_seconds or 0))

    async def _run(self) -> None:
        while True:
            if self._active():
                try:
                    await self.poll_once()
                except Exception:  # never let the loop die
                    LOG.exception("weather: poll failed")
                await asyncio.sleep(self.interval())
            else:
                await asyncio.sleep(15)

    async def check_provider(self) -> dict[str, Any]:
        """Fetch and decode once without sending anything (console "Check provider")."""
        wx = self._cfg.weather
        if wx.source not in PROVIDERS:
            return {"ok": False, "error": "choose a weather source first"}
        try:
            obs = await self._fetch(wx)
        except WeatherError as exc:
            return {"ok": False, "error": str(exc)}
        self.observation = obs
        node = self._cfg.node
        preview = weather_info(obs, node.latitude, node.longitude, wx.comment, rf=True)
        age = int(self._clock() - obs.observed_at.timestamp())
        return {"ok": True, "observation": obs.to_dict(), "age_seconds": age, "preview": preview}

    async def send_now(self) -> dict[str, Any]:
        """Poll and report immediately (console "Send weather report now")."""
        wx = self._cfg.weather
        if wx.source not in PROVIDERS:
            return {"ok": False, "error": "choose a weather source first"}
        try:
            obs = await self._fetch(wx)
        except WeatherError as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": self.last_error}
        self.observation = obs
        return await self._report(obs, force=True)

    def test_packet(self, case: str = "complete") -> APRSOutboundPacket:
        """Build a repeatable RF weather example without contacting a provider."""
        if case not in ("complete", "missing_rain"):
            raise WeatherError("unknown weather test case")
        node, wx = self._cfg.node, self._cfg.weather
        if not node.latitude and not node.longitude:
            raise WeatherError("node latitude/longitude are not set")
        obs = WeatherObservation(
            observed_at=datetime.fromtimestamp(self._clock(), timezone.utc),
            wind_direction=270, wind_speed_mph=5, wind_gust_mph=8,
            temperature_f=34, humidity=65, pressure_mb=1018.5,
            rain_1h_in=0 if case == "complete" else None,
            rain_24h_in=0 if case == "complete" else None,
            rain_midnight_in=0,
        )
        return APRSOutboundPacket(
            source=node.call.upper(),
            destination=self._cfg.beacon.destination.upper() or "APRS",
            path=_split_path(wx.path),
            info=weather_info(obs, node.latitude, node.longitude, " pyAPRS WX test", rf=True),
        )

    async def send_test_packet(self, case: str = "complete") -> dict[str, Any]:
        """Transmit one test packet on RF only, using the configured KISS transmitter."""
        packet = self.test_packet(case)
        if not self._cfg.safety.rf_transmit_enabled:
            return {"ok": False, "error": "RF transmit is disabled"}
        result = await self._transmitter.send(packet)
        if result.get("ok"):
            self.last_rf_at = self._clock()
            self.last_info = packet.info
            self.stats["sent_rf"] += 1
        return {"ok": bool(result.get("ok")), "error": result.get("error", ""),
                "packet": self.test_packet_dict(packet), "sent": ["rf"] if result.get("ok") else []}

    @staticmethod
    def test_packet_dict(packet: APRSOutboundPacket) -> dict[str, Any]:
        return {"source": packet.source, "destination": packet.destination,
                "path": list(packet.path), "info": packet.info}

    async def poll_once(self) -> dict[str, Any]:
        wx = self._cfg.weather
        self.last_poll_at = self._clock()
        self.stats["polls"] += 1
        try:
            obs = await self._fetch(wx)
        except WeatherError as exc:
            self.stats["poll_errors"] += 1
            self.last_error = str(exc)
            LOG.warning("weather: %s: %s", PROVIDERS.get(wx.source, wx.source), exc)
            return {"ok": False, "error": self.last_error}
        self.observation = obs
        self.last_error = ""
        return await self._report(obs)

    async def _report(self, obs: WeatherObservation, *, force: bool = False) -> dict[str, Any]:
        wx, node = self._cfg.weather, self._cfg.node
        now = self._clock()
        age = now - obs.observed_at.timestamp()
        if age > MAX_AGE_SECONDS:
            self.stats["skipped_stale"] += 1
            self.last_error = f"station data is stale ({int(age // 60)} min old); not reporting"
            return {"ok": False, "error": self.last_error}
        if not force and self._last_sent_obs == obs.observed_at:
            return {"ok": True, "sent": [], "note": "no new observation since last report"}
        if not node.latitude and not node.longitude:
            self.last_error = "node latitude/longitude are not set; weather reports need a position"
            return {"ok": False, "error": self.last_error}
        info = weather_info(obs, node.latitude, node.longitude, wx.comment)
        rf_info = weather_info(obs, node.latitude, node.longitude, wx.comment, rf=True)
        self.last_info = rf_info
        sent: list[str] = []
        if wx.send_rf and self._cfg.safety.rf_transmit_enabled and (
            force or self.last_rf_at is None or now - self.last_rf_at >= MIN_RF_INTERVAL - 5
        ):
            packet = APRSOutboundPacket(source=node.call.upper(),
                                        destination=self._cfg.beacon.destination.upper() or "APRS",
                                        path=_split_path(wx.path), info=rf_info)
            result = await self._transmitter.send(packet)
            if result.get("ok"):
                self.last_rf_at = now
                self.stats["sent_rf"] += 1
                sent.append("rf")
            else:
                self.last_error = f"RF send failed: {result.get('error', '')}"
        if wx.send_aprs_is and self._igate is not None:
            line = f"{node.call.upper()}>{self._cfg.beacon.destination.upper() or 'APRS'},TCPIP*:{info}"
            if self._igate.send_is_line(line):
                self.last_is_at = now
                self.stats["sent_aprs_is"] += 1
                sent.append("aprs-is")
        if sent:
            self._last_sent_obs = obs.observed_at
        if force and not sent:
            reasons = []
            if not wx.send_rf:
                reasons.append("RF sending is off")
            elif not self._cfg.safety.rf_transmit_enabled:
                reasons.append("RF transmit is disabled")
            if not wx.send_aprs_is:
                reasons.append("APRS-IS sending is off")
            elif self._igate is None or not self._igate.can_send_is():
                reasons.append("APRS-IS is not connected and verified")
            return {"ok": False, "error": self.last_error or "; ".join(reasons) or "nothing sent",
                    "info": rf_info, "rf_info": rf_info, "aprs_is_info": info}
        return {"ok": True, "sent": sent, "info": rf_info if "rf" in sent else info,
                "rf_info": rf_info, "aprs_is_info": info}

    def status(self) -> dict[str, Any]:
        wx = self._cfg.weather

        def iso(stamp: float | None) -> str:
            if stamp is None:
                return ""
            return datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace("+00:00", "Z")

        return {
            "enabled": wx.enabled,
            "source": wx.source,
            "provider": PROVIDERS.get(wx.source, ""),
            "runtime": "polling" if self._active() else "disabled",
            "interval_seconds": self.interval(),
            "send_rf": wx.send_rf,
            "send_aprs_is": wx.send_aprs_is,
            "observation": self.observation.to_dict() if self.observation else None,
            "last_poll_at": iso(self.last_poll_at),
            "last_rf_at": iso(self.last_rf_at),
            "last_aprs_is_at": iso(self.last_is_at),
            "last_info": self.last_info,
            "last_error": self.last_error,
            **self.stats,
        }
