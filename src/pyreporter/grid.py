"""Maidenhead grid square helpers."""
from __future__ import annotations

import re

_GRID_RE = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.IGNORECASE)


def grid_from_latlon(latitude: float, longitude: float, *, precision: int = 6) -> str:
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("latitude/longitude out of range")
    precision = 6 if precision >= 6 else 4
    lon = min(max(longitude + 180.0, 0.0), 359.999999)
    lat = min(max(latitude + 90.0, 0.0), 179.999999)
    a = ord("A")
    grid = [
        chr(a + int(lon // 20)),
        chr(a + int(lat // 10)),
    ]
    lon %= 20
    lat %= 10
    grid.extend([str(int(lon // 2)), str(int(lat // 1))])
    if precision >= 6:
        lon %= 2
        lat %= 1
        grid.extend([
            chr(a + int(lon / (2 / 24))).lower(),
            chr(a + int(lat / (1 / 24))).lower(),
        ])
    return "".join(grid)


def latlon_from_grid(grid: str) -> tuple[float, float]:
    value = grid.strip()
    if not _GRID_RE.match(value):
        raise ValueError("invalid grid square")
    value = value.upper()
    lon = (ord(value[0]) - ord("A")) * 20 - 180
    lat = (ord(value[1]) - ord("A")) * 10 - 90
    lon += int(value[2]) * 2
    lat += int(value[3])
    lon_size = 2.0
    lat_size = 1.0
    if len(value) >= 6:
        lon += (ord(value[4]) - ord("A")) * (2 / 24)
        lat += (ord(value[5]) - ord("A")) * (1 / 24)
        lon_size = 2 / 24
        lat_size = 1 / 24
    return round(lat + (lat_size / 2), 6), round(lon + (lon_size / 2), 6)
