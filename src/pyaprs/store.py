"""In-memory APRS heard-station store."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from pathlib import Path
import logging
import sqlite3
from math import asin, cos, radians, sin, sqrt
from threading import RLock
from typing import Any

from .aprs import APRSPacket

LOG = logging.getLogger(__name__)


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

    def __init__(
        self,
        *,
        max_packets: int = 200,
        db_path: str | Path | None = None,
        history_days: int = 30,
    ) -> None:
        self._stations: dict[str, HeardStation] = {}
        self._packets: deque[dict[str, Any]] = deque(maxlen=max_packets)
        self._station_packets: dict[str, deque[dict[str, Any]]] = {}
        self._max_packets = max_packets
        self._db_path = Path(db_path) if db_path else None
        self._lock = RLock()
        # Lightweight per-packet events for the activity cards (kept 24 h, not capped by max_packets).
        self._events: deque[tuple[float, str, str, str, bool]] = deque()
        # Packets older than this are deleted from the database (0 = keep everything).
        self.history_days = max(0, int(history_days or 0))
        self._last_prune = 0.0
        if self._db_path:
            self._init_db()
            self.prune()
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
        self._note_event(row, ts)
        if persist and self._db_path:
            self._persist_row(row)
            if ts.timestamp() - self._last_prune >= PRUNE_INTERVAL_SECONDS:
                self.prune()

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

    def _note_event(self, row: dict[str, Any], ts: datetime) -> None:
        stamp = ts.timestamp()
        self._events.append((
            stamp,
            str(row.get("channel") or "rf"),
            str(row.get("category") or ""),
            str(row.get("source") or "").upper(),
            bool(row.get("weather")),
        ))
        cutoff = stamp - EVENT_WINDOW_SECONDS
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()

    def activity_stats(
        self,
        *,
        node_lat: float | None = None,
        node_lon: float | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Counts for the activity cards: rolling windows per channel, last RF, reach."""
        t = (now or utc_now()).timestamp()
        with self._lock:
            events = list(self._events)
            stations = list(self._stations.values())

        def window(seconds: float, channel: str | None = None) -> list[tuple[float, str, str, str, bool]]:
            return [e for e in events if t - e[0] <= seconds and (channel is None or e[1] == channel)]

        hour, day = window(3600), window(EVENT_WINDOW_SECONDS)
        rf_hour, is_hour = window(3600, "rf"), window(3600, "aprs-is")
        rf_day = window(EVENT_WINDOW_SECONDS, "rf")
        last_rf = max((e for e in events if e[1] == "rf"), default=None, key=lambda e: e[0])
        farthest: dict[str, Any] | None = None
        if node_lat is not None and node_lon is not None:
            rf_calls = {e[3] for e in rf_day}
            for station in stations:
                if station.call not in rf_calls or station.latitude is None or station.longitude is None:
                    continue
                km = _distance_km(node_lat, node_lon, station.latitude, station.longitude)
                if farthest is None or km > farthest["km"]:
                    farthest = {"call": station.call, "km": round(km, 1)}
        return {
            "stations_10m": len({e[3] for e in window(600)}),
            "stations_1h": len({e[3] for e in hour}),
            "stations_24h": len({e[3] for e in day}),
            "rf_packets_1h": len(rf_hour),
            "rf_stations_1h": len({e[3] for e in rf_hour}),
            "rf_packets_24h": len(rf_day),
            "rf_stations_24h": len({e[3] for e in rf_day}),
            "is_packets_1h": len(is_hour),
            "is_stations_1h": len({e[3] for e in is_hour}),
            "messages_24h": sum(1 for e in day if e[2] == "message"),
            "weather_stations_24h": len({e[3] for e in day if e[4]}),
            "positioned_stations": sum(1 for s in stations if s.latitude is not None),
            "last_rf": {"call": last_rf[3], "at": iso_utc(datetime.fromtimestamp(last_rf[0], timezone.utc))}
            if last_rf else None,
            "farthest_rf": farthest,
        }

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

    def prune(self, *, now: datetime | None = None) -> int:
        """Delete stored packets older than history_days; returns the number deleted.

        Nothing reads the database beyond the newest max_packets rows and the last 24 h,
        so older rows only cost disk space."""
        current = now or utc_now()
        self._last_prune = current.timestamp()
        if not self._db_path or self.history_days <= 0:
            return 0
        cutoff = iso_utc(datetime.fromtimestamp(
            current.timestamp() - self.history_days * 86400, timezone.utc))
        deleted = 0
        with sqlite3.connect(self._db_path) as db:
            while True:   # in batches, so a big backlog never holds a long write lock
                cur = db.execute(
                    "DELETE FROM packets WHERE id IN "
                    "(SELECT id FROM packets WHERE received_at < ? LIMIT ?)",
                    (cutoff, PRUNE_BATCH),
                )
                db.commit()
                deleted += cur.rowcount
                if cur.rowcount < PRUNE_BATCH:
                    break
        if deleted:
            LOG.info("store: removed %d packets older than %d days", deleted, self.history_days)
        return deleted

    def _load_recent(self) -> None:
        assert self._db_path is not None
        with sqlite3.connect(self._db_path) as db:
            rows = db.execute(
                "SELECT row_json FROM packets ORDER BY id DESC LIMIT ?",
                (self._max_packets,),
            ).fetchall()
        with self._lock:
            for (row_json,) in reversed(rows):
                self._record_row(_upgrade_row(json.loads(row_json)), persist=False)
            self._load_events()

    def _load_events(self) -> None:
        """Rebuild 24 h of card counts after a restart (beyond the max_packets rows kept in memory)."""
        assert self._db_path is not None
        since = iso_utc(datetime.fromtimestamp(utc_now().timestamp() - EVENT_WINDOW_SECONDS, timezone.utc))
        with sqlite3.connect(self._db_path) as db:
            rows = db.execute(
                "SELECT row_json FROM packets WHERE received_at >= ? ORDER BY id", (since,),
            ).fetchall()
        self._events.clear()
        for (row_json,) in rows:
            row = _upgrade_row(json.loads(row_json))
            self._note_event(row, parse_utc(row["received_at"]))


EVENT_WINDOW_SECONDS = 24 * 3600
PRUNE_INTERVAL_SECONDS = 3600
PRUNE_BATCH = 5000
_TELEMETRY_SETUP_RE = re.compile(r"^(PARM|UNIT|EQNS|BITS)\.")


def _upgrade_row(row: dict[str, Any]) -> dict[str, Any]:
    """Rows saved before telemetry definitions (PARM./UNIT./EQNS./BITS.) were told apart
    from messages: re-label them as they load."""
    if row.get("category") == "message" and row.get("message_kind") == "message":
        setup = _TELEMETRY_SETUP_RE.match(str(row.get("text", "")))
        if setup:
            row["category"] = "telemetry"
            row["message_kind"] = f"telemetry-{setup.group(1).lower()}"
    return row


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(a))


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
