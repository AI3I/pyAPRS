"""Small APRS parser for AX.25 UI frames.

This module deliberately starts conservative. APRS has a large surface area:
position compression, MIC-E, weather, telemetry, objects/items, messages,
queries, and APRS-IS policy all deserve explicit handling. The first goal here
is to identify APRS UI frames and expose stable fields for higher-level code.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .ax25.frame import AX25Frame, FrameType, PID_NO_L3


@dataclass(frozen=True, slots=True)
class APRSPacket:
    source: str
    destination: str
    path: tuple[str, ...]
    info: str
    type_code: str
    category: str
    addressee: str = ""
    text: str = ""
    display_text: str = ""
    message_kind: str = ""
    message_id: str = ""
    object_name: str = ""
    object_alive: bool | None = None
    item_name: str = ""
    item_alive: bool | None = None
    latitude: float | None = None
    longitude: float | None = None
    symbol_table: str = ""
    symbol_code: str = ""
    course: int | None = None
    speed: int | None = None
    altitude_ft: int | None = None
    phg: dict[str, int | str] | None = None
    range_miles: int | None = None
    comment: str = ""
    weather: dict[str, float | int] | None = None


@dataclass(frozen=True, slots=True)
class APRSPosition:
    latitude: float
    longitude: float
    symbol_table: str
    symbol_code: str
    course: int | None = None
    speed: int | None = None
    altitude_ft: int | None = None
    phg: dict[str, int | str] | None = None
    range_miles: int | None = None
    comment: str = ""


_CATEGORIES = {
    "!": "position",
    '"': "reserved",
    "#": "peet-bros-weather",
    "$": "raw-gps",
    "%": "agremlo-df",
    "&": "reserved",
    "'": "mic-e",
    "(": "mic-e",
    "=": "position",
    "`": "mic-e",
    "/": "position-timestamp",
    "@": "position-timestamp",
    ">": "status",
    ":": "message",
    ";": "object",
    "<": "station-capabilities",
    ")": "item",
    "*": "peet-bros-weather",
    ",": "invalid",
    ".": "invalid",
    "T": "telemetry",
    "_": "weather",
    "?": "query",
    "[": "maidenhead-grid",
    "{": "user-defined",
    "}": "third-party",
}

_POSITION_RE = re.compile(
    r"^(?P<lat_deg>\d{2})(?P<lat_min>\d{2}\.\d{2})(?P<lat_hemi>[NS])"
    r"(?P<table>[/\\A-Z0-9])"
    r"(?P<lon_deg>\d{3})(?P<lon_min>\d{2}\.\d{2})(?P<lon_hemi>[EW])"
    r"(?P<symbol>.)"
    r"(?P<rest>.*)$"
)
_COURSE_SPEED_RE = re.compile(r"^(?P<course>\d{3})/(?P<speed>\d{3})(?P<comment>.*)$")
_ALTITUDE_RE = re.compile(r"^/A=(?P<altitude>\d{6})(?P<comment>.*)$")
_PHG_RE = re.compile(r"^PHG(?P<power>\d)(?P<height>\d)(?P<gain>\d)(?P<directivity>\d)(?P<comment>.*)$")
_RANGE_RE = re.compile(r"^RNG(?P<range>\d{4})(?P<comment>.*)$")
_OBJECT_TIME_RE = re.compile(r"^\d{6}[zh/]")
_WEATHER_RE = re.compile(
    r"(?:c(?P<wind_direction>\d{3}|\.{3}))?"
    r"(?:s(?P<wind_speed>\d{3}|\.{3}))?"
    r"(?:g(?P<wind_gust>\d{3}|\.{3}))?"
    r"(?:t(?P<temperature_f>-\d{2}|\d{3}|\.{3}))?"
    r"(?:r(?P<rain_1h>\d{3}|\.{3}))?"
    r"(?:p(?P<rain_24h>\d{3}|\.{3}))?"
    r"(?:P(?P<rain_since_midnight>\d{3}|\.{3}))?"
    r"(?:h(?P<humidity>\d{2}|100|\.{2,3}))?"
    r"(?:b(?P<pressure>\d{5}|\.{5}))?"
    r"(?:L(?P<luminosity>\d{3})|l(?P<luminosity_1000>\d{3}))?"
)
_MESSAGE_ID_RE = re.compile(r"^[!-z|~]{1,5}$")


def parse_ax25_ui(frame: AX25Frame) -> APRSPacket | None:
    """Return an APRS packet for a plain-text AX.25 UI frame, if applicable."""
    if frame.frame_type is not FrameType.UI or frame.pid != PID_NO_L3:
        return None
    info = frame.info.decode("latin-1", errors="replace")
    if not info:
        return None
    return parse_info(
        source=str(frame.src).upper(),
        destination=str(frame.dest).upper(),
        path=tuple(str(addr).upper() for addr in frame.repeaters),
        info=info,
    )


def parse_info(
    *,
    source: str,
    destination: str,
    path: tuple[str, ...] = (),
    info: str,
) -> APRSPacket | None:
    """Parse APRS information text into a stable, minimal packet model."""
    if not info:
        return None
    type_code = info[0]
    category = _CATEGORIES.get(type_code, "other")
    addressee = ""
    message_kind = ""
    message_id = ""
    text = info if category == "other" else info[1:]

    if type_code == ":":
        message = _parse_message_payload(info)
        if message:
            addressee, text, message_kind, message_id = message
            # PARM./UNIT./EQNS./BITS. "messages" (usually to the sender itself) define the
            # sender's telemetry channels (APRS 1.01 ch. 13). They are not messages to anyone.
            setup = _TELEMETRY_SETUP_RE.match(text) if message_kind == "message" else None
            if setup:
                category = "telemetry"
                message_kind = f"telemetry-{setup.group(1).lower()}"
        else:
            category = "other"
    elif type_code == ">":
        text = info[1:]
    object_name = ""
    object_alive = None
    item_name = ""
    item_alive = None
    position = _parse_position_payload(type_code, text)
    if position is None and category == "mic-e":
        position = _parse_mic_e_payload(destination, text)
    if type_code == ";":
        object_name, object_alive, object_payload = _parse_object_payload(text)
        if object_payload:
            position = _parse_position_payload("!", object_payload, allow_compressed=False)
    elif type_code == ")" and len(text) >= 2:
        item_alive = "!" in text[:12]
        separator = "!" if item_alive else "_"
        name, sep, item_payload = text.partition(separator)
        if sep:
            item_name = name.strip()
            position = _parse_position_payload("!", item_payload)
    weather = _parse_weather_payload(type_code, text, position)
    comment = position.comment if position else ""
    display_text = _display_text(category, text=text, comment=comment, weather=weather)

    return APRSPacket(
        source=source.upper(),
        destination=destination.upper(),
        path=path,
        info=info,
        type_code=type_code,
        category=category,
        addressee=addressee,
        text=text,
        display_text=display_text,
        message_kind=message_kind,
        message_id=message_id,
        object_name=object_name,
        object_alive=object_alive,
        item_name=item_name,
        item_alive=item_alive,
        latitude=position.latitude if position else None,
        longitude=position.longitude if position else None,
        symbol_table=position.symbol_table if position else "",
        symbol_code=position.symbol_code if position else "",
        course=position.course if position else None,
        speed=position.speed if position else None,
        altitude_ft=position.altitude_ft if position else None,
        phg=position.phg if position else None,
        range_miles=position.range_miles if position else None,
        comment=comment,
        weather=weather,
    )


_TELEMETRY_SETUP_RE = re.compile(r"^(PARM|UNIT|EQNS|BITS)\.")


def _parse_message_payload(info: str) -> tuple[str, str, str, str] | None:
    """Parse APRS message data type ':' per the fixed addressee/body layout."""
    if len(info) < 11 or info[10] != ":":
        return None
    addressee = info[1:10].strip()
    if not addressee:
        return None
    body = info[11:]
    if body.startswith("ack") and len(body) > 3:
        return addressee, "", "ack", body[3:]
    if body.startswith("rej") and len(body) > 3:
        return addressee, "", "rej", body[3:]

    message_id = ""
    marker = body.rfind("{")
    if marker != -1:
        candidate = body[marker + 1:]
        if _MESSAGE_ID_RE.match(candidate):
            message_id = candidate
            body = body[:marker]
    return addressee, body, "message", message_id


def _parse_object_payload(payload: str) -> tuple[str, bool | None, str]:
    if len(payload) >= 17 and payload[9] in "*_" and _OBJECT_TIME_RE.match(payload[10:17]):
        return payload[:9].strip(), payload[9] == "*", payload[17:]
    for index, marker in enumerate(payload[:10]):
        if marker not in "*_":
            continue
        timestamp = payload[index + 1:index + 8]
        if _OBJECT_TIME_RE.match(timestamp):
            return payload[:index].strip(), marker == "*", payload[index + 8:]
    return payload[:9].strip(), None, ""


def _display_text(
    category: str,
    *,
    text: str,
    comment: str,
    weather: dict[str, float | int] | None,
) -> str:
    if weather:
        return ""
    if category == "mic-e":
        return _display_mic_e_comment(comment)
    if category in ("position", "position-timestamp", "object", "item"):
        return _display_position_comment(comment)
    return comment or text


def _display_position_comment(comment: str) -> str:
    value = comment.strip()
    if not value:
        return ""
    if value.startswith("!|") and value.endswith("|"):
        return ""
    if value.startswith("|") and value.endswith("|"):
        return ""
    if len(value) >= 5 and value.startswith("!") and value[4] == "!":
        value = value[5:].strip()
    if len(value) > 1 and value.startswith("/") and value[1].isdigit():
        value = value[1:].strip()
    return value


def _display_mic_e_comment(comment: str) -> str:
    value = comment.strip()
    had_telemetry_prefix = False
    if 0 < value.find("}") <= 5:
        suffix = value[value.find("}") + 1:].strip()
        if suffix and any(char.isalnum() for char in suffix):
            value = suffix
            had_telemetry_prefix = True
        else:
            return ""
    if len(value) > 2 and value.startswith("]") and value.endswith("="):
        inner = value[1:-1].strip()
        if inner:
            return inner
    if had_telemetry_prefix and re.search(r"_[0-9]$", value):
        value = value[:-2].rstrip()
    return value


def _parse_position_payload(
    type_code: str,
    payload: str,
    *,
    allow_compressed: bool = True,
) -> APRSPosition | None:
    if type_code in ("/", "@"):
        payload = payload[7:] if len(payload) >= 7 else ""
    if type_code not in ("!", "=", "/", "@"):
        return None
    match = _POSITION_RE.match(payload)
    if not match:
        if not allow_compressed:
            return None
        return _parse_compressed_position_payload(payload)
    lat = _degrees(
        int(match.group("lat_deg")),
        float(match.group("lat_min")),
        match.group("lat_hemi"),
    )
    lon = _degrees(
        int(match.group("lon_deg")),
        float(match.group("lon_min")),
        match.group("lon_hemi"),
    )
    rest = match.group("rest")
    course = None
    speed = None
    altitude_ft = None
    phg = None
    range_miles = None
    comment = rest
    cs = _COURSE_SPEED_RE.match(rest)
    if cs:
        course = int(cs.group("course"))
        speed = int(cs.group("speed"))
        comment = cs.group("comment")
    altitude_ft, phg, range_miles, comment = _parse_position_extensions(comment)
    return APRSPosition(
        latitude=lat,
        longitude=lon,
        symbol_table=match.group("table"),
        symbol_code=match.group("symbol"),
        course=course,
        speed=speed,
        altitude_ft=altitude_ft,
        phg=phg,
        range_miles=range_miles,
        comment=comment,
    )


def _parse_phg(power: str, height: str, gain: str, directivity: str) -> dict[str, int | str]:
    directivity_degrees = int(directivity) * 45
    return {
        "raw": f"PHG{power}{height}{gain}{directivity}",
        "power_watts": int(power) ** 2,
        "height_ft": 10 * (2 ** int(height)),
        "gain_db": int(gain),
        "directivity_degrees": directivity_degrees,
    }


def _parse_position_extensions(
    comment: str,
) -> tuple[int | None, dict[str, int | str] | None, int | None, str]:
    altitude_ft = None
    phg = None
    range_miles = None
    changed = True
    while changed:
        changed = False
        altitude = _ALTITUDE_RE.match(comment)
        if altitude:
            altitude_ft = int(altitude.group("altitude"))
            comment = altitude.group("comment")
            changed = True
            continue
        range_match = _RANGE_RE.match(comment)
        if range_match:
            range_miles = int(range_match.group("range"))
            comment = range_match.group("comment")
            changed = True
            continue
        phg_match = _PHG_RE.match(comment)
        if phg_match:
            phg = _parse_phg(
                phg_match.group("power"),
                phg_match.group("height"),
                phg_match.group("gain"),
                phg_match.group("directivity"),
            )
            comment = phg_match.group("comment")
            changed = True
    return altitude_ft, phg, range_miles, comment


def _parse_compressed_position_payload(payload: str) -> APRSPosition | None:
    if len(payload) < 10:
        return None
    symbol_table = payload[0]
    lat_text = payload[1:5]
    lon_text = payload[5:9]
    symbol_code = payload[9]
    if not _compressed_chars(lat_text + lon_text):
        return None
    lat = 90.0 - (_base91(lat_text) / 380926.0)
    lon = -180.0 + (_base91(lon_text) / 190463.0)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return APRSPosition(
        latitude=round(lat, 6),
        longitude=round(lon, 6),
        symbol_table=symbol_table,
        symbol_code=symbol_code,
        comment=payload[10:],
    )


def _compressed_chars(text: str) -> bool:
    return all(33 <= ord(char) <= 123 for char in text)


def _base91(text: str) -> int:
    value = 0
    for char in text:
        value = (value * 91) + (ord(char) - 33)
    return value


def _parse_mic_e_payload(destination: str, payload: str) -> APRSPosition | None:
    dest = destination.upper().split("-", 1)[0]
    if len(dest) != 6 or len(payload) < 8:
        return None
    lat_digits = [_mic_e_digit(char) for char in dest]
    if any(digit is None for digit in lat_digits):
        return None
    lat_minutes = float(
        f"{lat_digits[2]}{lat_digits[3]}.{lat_digits[4]}{lat_digits[5]}"
    )
    lat = int(f"{lat_digits[0]}{lat_digits[1]}") + (lat_minutes / 60.0)
    if _mic_e_is_south(dest[3]):
        lat *= -1

    lon_deg = ord(payload[0]) - 28
    if _mic_e_has_longitude_offset(dest[4]):
        lon_deg += 100
    if lon_deg >= 180:
        lon_deg -= 180
    lon_min = ord(payload[1]) - 28
    if lon_min >= 60:
        lon_min -= 60
    lon_hundredths = ord(payload[2]) - 28
    if not (0 <= lon_deg <= 179 and 0 <= lon_min <= 59 and 0 <= lon_hundredths <= 99):
        return None
    lon = lon_deg + ((lon_min + (lon_hundredths / 100.0)) / 60.0)
    if _mic_e_is_west(dest[5]):
        lon *= -1

    speed_course = _parse_mic_e_speed_course(payload[3:6])
    return APRSPosition(
        latitude=round(lat, 6),
        longitude=round(lon, 6),
        symbol_table=payload[7],
        symbol_code=payload[6],
        course=speed_course[1],
        speed=speed_course[0],
        comment=payload[8:],
    )


def _mic_e_digit(char: str) -> int | None:
    if "0" <= char <= "9":
        return int(char)
    if "A" <= char <= "J":
        return ord(char) - ord("A")
    if "P" <= char <= "Y":
        return ord(char) - ord("P")
    return None


def _mic_e_is_south(char: str) -> bool:
    return char in "0123456789ABCDEFGHIJKL"


def _mic_e_has_longitude_offset(char: str) -> bool:
    return char in "PQRSTUVWXYZ"


def _mic_e_is_west(char: str) -> bool:
    return char in "PQRSTUVWXYZ"


def _parse_mic_e_speed_course(text: str) -> tuple[int | None, int | None]:
    if len(text) < 3:
        return None, None
    speed = ((ord(text[0]) - 28) * 10) + ((ord(text[1]) - 28) // 10)
    course = (((ord(text[1]) - 28) % 10) * 100) + (ord(text[2]) - 28)
    if speed >= 800:
        speed -= 800
    if course >= 400:
        course -= 400
    if not (0 <= speed <= 799):
        speed = None
    if not (0 <= course <= 360):
        course = None
    return speed, course


def _parse_weather_payload(
    type_code: str,
    payload: str,
    position: APRSPosition | None,
) -> dict[str, float | int] | None:
    weather_text = ""
    if type_code == "_":
        weather_text = payload[8:] if len(payload) >= 8 else payload
    elif position and position.symbol_code == "_":
        weather_text = position.comment
    if not weather_text:
        return None
    match = next((item for item in _WEATHER_RE.finditer(weather_text) if item.group(0)), None)
    if not match:
        return None
    weather: dict[str, float | int] = {}
    for key, value in match.groupdict().items():
        parsed = _parse_weather_value(key, value)
        if parsed is not None:
            weather["luminosity" if key == "luminosity_1000" else key] = parsed
    return weather or None


def _parse_weather_value(key: str, value: str | None) -> float | int | None:
    if not value or "." in value:
        return None
    number = int(value)
    if key == "humidity" and number == 0:
        return 100            # APRS: h00 means 100%
    if key == "luminosity_1000":
        return number + 1000
    if key.startswith("rain_"):
        return round(number / 100.0, 2)
    if key == "pressure":
        return round(number / 10.0, 1)
    return number


def _degrees(degrees: int, minutes: float, hemi: str) -> float:
    value = degrees + (minutes / 60.0)
    if hemi in ("S", "W"):
        value *= -1
    return round(value, 6)
