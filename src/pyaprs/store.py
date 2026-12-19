"""In-memory APRS heard-station store."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any

from .aprs import APRSPacket


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(slots=True)
class HeardStation:
    call: str
    first_heard: datetime
    last_heard: datetime
    packets: int = 0
    destination: str = ""
    path: tuple[str, ...] = ()
    category: str = ""
    type_code: str = ""
    addressee: str = ""
    text: str = ""
    display_text: str = ""
    message_kind: str = ""
    message_id: str = ""
    object_name: str = ""
    object_alive: bool | None = None
    item_name: str = ""
    item_alive: bool | None = None
    info: str = ""
    port: int | None = None
    channel: str = "rf"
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

    def update(
        self,
        packet: APRSPacket,
        *,
        received_at: datetime,
        port: int | None,
        channel: str,
    ) -> None:
        self.last_heard = received_at
        self.packets += 1
        self.destination = packet.destination
        self.path = packet.path
        self.category = packet.category
        self.type_code = packet.type_code
        self.addressee = packet.addressee
        self.text = packet.text
        self.display_text = packet.display_text
        self.message_kind = packet.message_kind
        self.message_id = packet.message_id
        self.object_name = packet.object_name
        self.object_alive = packet.object_alive
        self.item_name = packet.item_name
        self.item_alive = packet.item_alive
        self.info = packet.info
        self.port = port
        self.channel = channel
        if packet.latitude is not None and packet.longitude is not None:
            self.latitude = packet.latitude
            self.longitude = packet.longitude
            self.symbol_table = packet.symbol_table
            self.symbol_code = packet.symbol_code
            self.course = packet.course
            self.speed = packet.speed
            self.altitude_ft = packet.altitude_ft
            self.phg = packet.phg
            self.range_miles = packet.range_miles
            self.comment = packet.comment
        if packet.weather:
            self.weather = packet.weather

    def to_dict(self) -> dict[str, Any]:
        return {
            "call": self.call,
            "first_heard": iso_utc(self.first_heard),
            "last_heard": iso_utc(self.last_heard),
            "packets": self.packets,
            "destination": self.destination,
            "path": list(self.path),
            "category": self.category,
            "type_code": self.type_code,
            "addressee": self.addressee,
            "text": self.text,
            "display_text": self.display_text,
            "message_kind": self.message_kind,
            "message_id": self.message_id,
            "object_name": self.object_name,
            "object_alive": self.object_alive,
            "item_name": self.item_name,
            "item_alive": self.item_alive,
            "info": self.info,
            "port": self.port,
            "channel": self.channel,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "symbol_table": self.symbol_table,
            "symbol_code": self.symbol_code,
            "course": self.course,
            "speed": self.speed,
            "altitude_ft": self.altitude_ft,
            "phg": self.phg,
            "range_miles": self.range_miles,
            "comment": self.comment,
            "weather": self.weather,
        }


class APRSHeardStore:
    """Small process-local store for recently heard APRS stations and packets."""

    def __init__(self, *, max_packets: int = 200, db_path: str | Path | None = None) -> None:
        self._stations: dict[str, HeardStation] = {}
        self._packets: deque[dict[str, Any]] = deque(maxlen=max_packets)
        self._station_packets: dict[str, deque[dict[str, Any]]] = {}
        self._max_packets = max_packets
        self._db_path = Path(db_path) if db_path else None
        self._lock = RLock()
        if self._db_path:
            self._init_db()
            self._load_recent()

    def record(
        self,
        packet: APRSPacket,
        *,
        received_at: datetime | None = None,
        port: int | None = None,
        channel: str = "rf",
    ) -> None:
        ts = received_at or utc_now()
        call = packet.source.upper()
        row = _packet_row(packet, received_at=ts, port=port, channel=channel)
        with self._lock:
            self._record_row(row, persist=True)

    def _record_row(self, row: dict[str, Any], *, persist: bool) -> None:
        ts = parse_utc(row["received_at"])
        call = str(row["source"]).upper()
        station = self._stations.get(call)
        if station is None:
            station = HeardStation(call=call, first_heard=ts, last_heard=ts)
            self._stations[call] = station
        _update_station_from_row(station, row, ts)
        self._packets.appendleft(row)
        station_packets = self._station_packets.setdefault(call, deque(maxlen=self._max_packets))
        station_packets.appendleft(row)
        if persist and self._db_path:
            self._persist_row(row)

    def stations(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = sorted(
                self._stations.values(),
                key=lambda station: station.last_heard,
                reverse=True,
            )
            return [station.to_dict() for station in rows[:limit]]

    def packets(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._packets)[:limit]

    def messages(self, *, limit: int = 50, channel: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = [
                row for row in self._packets
                if row.get("category") == "message"
                and (channel is None or row.get("channel") == channel)
            ]
            return rows[:limit]

    def station_packets(self, call: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._station_packets.get(call.upper(), ()))[:limit]

    def station_detail(self, call: str, *, limit: int = 50) -> dict[str, Any] | None:
        with self._lock:
            station = self._stations.get(call.upper())
            if station is None:
                return None
            return {
                "station": station.to_dict(),
                "packets": list(self._station_packets.get(call.upper(), ()))[:limit],
            }

    def map_stations(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = [
                station for station in self._stations.values()
                if station.latitude is not None and station.longitude is not None
            ]
            rows.sort(key=lambda station: station.last_heard, reverse=True)
            return [station.to_dict() for station in rows[:limit]]

    def summary(self) -> dict[str, int]:
        with self._lock:
            return {
                "stations": len(self._stations),
                "packets": len(self._packets),
            }

    def _init_db(self) -> None:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS packets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    row_json TEXT NOT NULL
                )
                """
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_packets_source ON packets(source)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_packets_received ON packets(received_at)")

    def _persist_row(self, row: dict[str, Any]) -> None:
        assert self._db_path is not None
        with sqlite3.connect(self._db_path) as db:
            db.execute(
                "INSERT INTO packets (received_at, source, row_json) VALUES (?, ?, ?)",
                (row["received_at"], row["source"], json.dumps(row, sort_keys=True)),
            )

    def _load_recent(self) -> None:
        assert self._db_path is not None
        with sqlite3.connect(self._db_path) as db:
            rows = db.execute(
                "SELECT row_json FROM packets ORDER BY id DESC LIMIT ?",
                (self._max_packets,),
            ).fetchall()
        with self._lock:
            for (row_json,) in reversed(rows):
                self._record_row(json.loads(row_json), persist=False)


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _packet_row(
    packet: APRSPacket,
    *,
    received_at: datetime,
    port: int | None,
    channel: str,
) -> dict[str, Any]:
    return {
        "received_at": iso_utc(received_at),
        "source": packet.source,
        "destination": packet.destination,
        "path": list(packet.path),
        "category": packet.category,
        "type_code": packet.type_code,
        "addressee": packet.addressee,
        "text": packet.text,
        "display_text": packet.display_text,
        "message_kind": packet.message_kind,
        "message_id": packet.message_id,
        "object_name": packet.object_name,
        "object_alive": packet.object_alive,
        "item_name": packet.item_name,
        "item_alive": packet.item_alive,
        "info": packet.info,
        "port": port,
        "channel": channel,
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
    }


def _update_station_from_row(station: HeardStation, row: dict[str, Any], ts: datetime) -> None:
    station.last_heard = ts
    station.packets += 1
    station.destination = str(row.get("destination", ""))
    station.path = tuple(row.get("path", ()))
    station.category = str(row.get("category", ""))
    station.type_code = str(row.get("type_code", ""))
    station.addressee = str(row.get("addressee", ""))
    station.text = str(row.get("text", ""))
    station.display_text = str(row.get("display_text", ""))
    station.message_kind = str(row.get("message_kind", ""))
    station.message_id = str(row.get("message_id", ""))
    station.object_name = str(row.get("object_name", ""))
    station.object_alive = row.get("object_alive")
    station.item_name = str(row.get("item_name", ""))
    station.item_alive = row.get("item_alive")
    station.info = str(row.get("info", ""))
    station.port = row.get("port")
    station.channel = str(row.get("channel", ""))
    if row.get("latitude") is not None and row.get("longitude") is not None:
        station.latitude = row["latitude"]
        station.longitude = row["longitude"]
        station.symbol_table = str(row.get("symbol_table", ""))
        station.symbol_code = str(row.get("symbol_code", ""))
        station.course = row.get("course")
        station.speed = row.get("speed")
        station.altitude_ft = row.get("altitude_ft")
        station.phg = row.get("phg")
        station.range_miles = row.get("range_miles")
        station.comment = str(row.get("comment", ""))
    if row.get("weather"):
        station.weather = row["weather"]
