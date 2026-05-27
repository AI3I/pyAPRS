"""Small APRS parser for AX.25 UI frames.

This module deliberately starts conservative. APRS has a large surface area:
position compression, MIC-E, weather, telemetry, objects/items, messages,
queries, and APRS-IS policy all deserve explicit handling. The first goal here
is to identify APRS UI frames and expose stable fields for higher-level code.
"""
from __future__ import annotations

from dataclasses import dataclass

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


_CATEGORIES = {
    "!": "position",
    "=": "position",
    "/": "position-timestamp",
    "@": "position-timestamp",
    ">": "status",
    ":": "message",
    ";": "object",
    ")": "item",
    "_": "weather",
    "T": "telemetry",
    "?": "query",
}


def parse_ax25_ui(frame: AX25Frame) -> APRSPacket | None:
    """Return an APRS packet for a plain-text AX.25 UI frame, if applicable."""
    if frame.frame_type is not FrameType.UI or frame.pid != PID_NO_L3:
        return None
    info = frame.info.decode("ascii", errors="replace")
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
    text = info[1:]

    if type_code == ":" and len(info) >= 11:
        addressee = info[1:10].strip()
        if info[10] == ":":
            text = info[11:]
        else:
            text = info[10:]
    elif type_code == ">":
        text = info[1:]

    return APRSPacket(
        source=source.upper(),
        destination=destination.upper(),
        path=path,
        info=info,
        type_code=type_code,
        category=category,
        addressee=addressee,
        text=text,
    )
