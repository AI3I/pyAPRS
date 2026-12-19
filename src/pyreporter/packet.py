"""APRS packet generation helpers."""
from __future__ import annotations

from dataclasses import dataclass

from .ax25.frame import AX25Address, AX25Frame


@dataclass(frozen=True, slots=True)
class APRSOutboundPacket:
    source: str
    destination: str
    path: tuple[str, ...]
    info: str

    def ax25_frame(self) -> AX25Frame:
        return AX25Frame.ui(
            dest=AX25Address.parse(self.destination),
            src=AX25Address.parse(self.source),
            repeaters=[AX25Address.parse(item) for item in self.path if item],
            info=self.info.encode("latin-1", errors="replace"),
        )


def build_status_packet(
    *,
    source: str,
    destination: str = "APRS",
    path: str = "",
    text: str,
) -> APRSOutboundPacket:
    info = text if text.startswith(">") else f">{text}"
    return APRSOutboundPacket(
        source=source.upper(),
        destination=destination.upper(),
        path=_split_path(path),
        info=info,
    )


def build_position_beacon(
    *,
    source: str,
    latitude: float,
    longitude: float,
    destination: str = "APRS",
    path: str = "",
    symbol_table: str = "/",
    symbol_code: str = ">",
    comment: str = "",
) -> APRSOutboundPacket:
    lat = _format_lat(latitude)
    lon = _format_lon(longitude)
    return APRSOutboundPacket(
        source=source.upper(),
        destination=destination.upper(),
        path=_split_path(path),
        info=f"!{lat}{symbol_table}{lon}{symbol_code}{comment}",
    )


def build_weather_packet(
    *,
    source: str,
    destination: str = "APRS",
    path: str = "",
    wind_direction: int | None = None,
    wind_speed: int | None = None,
    wind_gust: int | None = None,
    temperature_f: int | None = None,
    humidity: int | None = None,
    pressure: float | None = None,
) -> APRSOutboundPacket:
    parts = ["_000000z"]
    if wind_direction is not None:
        parts.append(f"c{wind_direction:03d}")
    if wind_speed is not None:
        parts.append(f"s{wind_speed:03d}")
    if wind_gust is not None:
        parts.append(f"g{wind_gust:03d}")
    if temperature_f is not None:
        parts.append(f"t{temperature_f:03d}")
    if humidity is not None:
        parts.append(f"h{humidity:02d}" if humidity < 100 else "h00")
    if pressure is not None:
        parts.append(f"b{int(round(pressure * 10)):05d}")
    return APRSOutboundPacket(
        source=source.upper(),
        destination=destination.upper(),
        path=_split_path(path),
        info="".join(parts),
    )


def _split_path(path: str) -> tuple[str, ...]:
    return tuple(item.strip().upper() for item in path.split(",") if item.strip())


def _format_lat(latitude: float) -> str:
    hemi = "N" if latitude >= 0 else "S"
    value = abs(latitude)
    degrees = int(value)
    minutes = (value - degrees) * 60
    return f"{degrees:02d}{minutes:05.2f}{hemi}"


def _format_lon(longitude: float) -> str:
    hemi = "E" if longitude >= 0 else "W"
    value = abs(longitude)
    degrees = int(value)
    minutes = (value - degrees) * 60
    return f"{degrees:03d}{minutes:05.2f}{hemi}"
