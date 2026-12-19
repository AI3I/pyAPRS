from __future__ import annotations

from pyaprs.aprs import parse_info
from pyaprs.ax25.frame import AX25Address, AX25Frame
from pyaprs.config import KissConfig
from pyaprs.runtime import KissTCPReceiver, aprs_is_passcode, parse_aprs_is_line
from pyaprs.store import APRSHeardStore


def test_heard_store_records_latest_station_state():
    store = APRSHeardStore()
    first = parse_info(source="ai3i-7", destination="aprs", info=">first")
    second = parse_info(source="AI3I-7", destination="APRS", info=">second")

    assert first is not None
    assert second is not None
    store.record(first, port=0)
    store.record(second, port=0)

    stations = store.stations()
    assert len(stations) == 1
    assert stations[0]["call"] == "AI3I-7"
    assert stations[0]["packets"] == 2
    assert stations[0]["text"] == "second"
    assert store.summary() == {"stations": 1, "packets": 2}


def test_heard_store_tracks_station_position():
    store = APRSHeardStore()
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="!4903.50N/07201.75W>Test comment",
    )
    assert packet is not None

    store.record(packet, port=0, channel="rf")

    station = store.stations()[0]
    assert station["latitude"] == 49.058333
    assert station["longitude"] == -72.029167
    assert station["comment"] == "Test comment"
    assert station["channel"] == "rf"
    assert store.map_stations()[0]["call"] == "AI3I-7"


def test_heard_store_tracks_station_packet_history_and_weather():
    store = APRSHeardStore(max_packets=5)
    first = parse_info(source="WX1", destination="APRS", info=">boot")
    second = parse_info(
        source="WX1",
        destination="APRS",
        info="!4903.50N/07201.75W_c090s012g020t075h50b10132",
    )
    assert first is not None
    assert second is not None

    store.record(first, channel="rf")
    store.record(second, channel="aprs-is")

    detail = store.station_detail("wx1")
    assert detail is not None
    assert detail["station"]["call"] == "WX1"
    assert detail["station"]["weather"]["temperature_f"] == 75
    assert len(detail["packets"]) == 2
    assert detail["packets"][0]["weather"]["pressure"] == 1013.2
    assert store.station_packets("WX1")[1]["text"] == "boot"


def test_heard_store_persists_recent_activity_to_sqlite(tmp_path):
    db_path = tmp_path / "activity.sqlite3"
    store = APRSHeardStore(db_path=db_path)
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="!4903.50N/07201.75W>persisted",
    )
    assert packet is not None
    store.record(packet, channel="injected")

    loaded = APRSHeardStore(db_path=db_path)

    assert loaded.summary() == {"stations": 1, "packets": 1}
    assert loaded.stations()[0]["call"] == "AI3I-7"
    assert loaded.stations()[0]["comment"] == "persisted"
    assert loaded.packets()[0]["channel"] == "injected"


def test_kiss_receiver_handles_ax25_ui_frame():
    store = APRSHeardStore()
    cfg = KissConfig(transport="tcp", default_port=0)
    receiver = KissTCPReceiver(cfg, store)
    frame = AX25Frame.ui(
        dest=AX25Address.parse("APRS"),
        src=AX25Address.parse("AI3I-7"),
        info=b">pyAPRS test",
    )

    receiver._handle_kiss_frame(0, 0, frame.encode())

    assert receiver.status()["frames_received"] == 1
    assert receiver.status()["packets_received"] == 1
    assert store.stations()[0]["call"] == "AI3I-7"


def test_kiss_receiver_ignores_other_ports():
    store = APRSHeardStore()
    cfg = KissConfig(transport="tcp", default_port=1)
    receiver = KissTCPReceiver(cfg, store)
    frame = AX25Frame.ui(
        dest=AX25Address.parse("APRS"),
        src=AX25Address.parse("AI3I-7"),
        info=b">pyAPRS test",
    )

    receiver._handle_kiss_frame(0, 0, frame.encode())

    assert receiver.status()["frames_received"] == 0
    assert store.stations() == []


def test_parse_aprs_is_line():
    packet = parse_aprs_is_line(
        "AI3I-7>APRS,TCPIP*,qAC,T2TEST:!4903.50N/07201.75W>via aprs-is"
    )

    assert packet is not None
    assert packet.source == "AI3I-7"
    assert packet.destination == "APRS"
    assert packet.path == ("TCPIP*", "qAC", "T2TEST")
    assert packet.latitude == 49.058333


def test_aprs_is_passcode_ignores_ssid():
    assert aprs_is_passcode("AI3I") == aprs_is_passcode("AI3I-10")
    assert isinstance(aprs_is_passcode("AI3I"), int)


def test_activity_stats_windows_channels_and_reach(tmp_path):
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    store = APRSHeardStore(db_path=tmp_path / "heard.db")
    near = parse_info(source="N1RF", destination="APRS", info="!4045.10N/07933.08W>near")
    far = parse_info(source="N2RF", destination="APRS", info="!4100.00N/08000.00W>far")
    net = parse_info(source="N3IS", destination="APRS", info=">from the internet")
    old = parse_info(source="N4OLD", destination="APRS", info=">yesterday")
    store.record(near, received_at=now - timedelta(minutes=5), channel="rf")
    store.record(far, received_at=now - timedelta(minutes=30), channel="rf")
    store.record(net, received_at=now - timedelta(minutes=2), channel="aprs-is")
    store.record(old, received_at=now - timedelta(hours=30), channel="rf")

    stats = store.activity_stats(node_lat=40.75163, node_lon=-79.55140, now=now)
    assert stats["stations_10m"] == 2
    assert stats["stations_1h"] == 3
    assert stats["stations_24h"] == 3
    assert stats["rf_stations_1h"] == 2
    assert stats["is_packets_1h"] == 1
    assert stats["last_rf"]["call"] == "N1RF"
    assert stats["farthest_rf"]["call"] == "N2RF"
    assert stats["farthest_rf"]["km"] > 30

    reloaded = APRSHeardStore(db_path=tmp_path / "heard.db")
    assert reloaded.activity_stats(now=now)["rf_packets_24h"] >= 0


def test_old_telemetry_definition_rows_load_as_telemetry():
    from pyaprs.store import _upgrade_row
    row = _upgrade_row({"category": "message", "message_kind": "message", "text": "UNIT.Volts,degF"})
    assert row["category"] == "telemetry" and row["message_kind"] == "telemetry-unit"
    keep = _upgrade_row({"category": "message", "message_kind": "message", "text": "hello"})
    assert keep["category"] == "message"


def test_store_prunes_packets_older_than_history_days(tmp_path):
    import sqlite3
    from datetime import timedelta
    from pyaprs.runtime import parse_aprs_is_line
    from pyaprs.store import APRSHeardStore, utc_now

    db = tmp_path / "activity.sqlite3"
    store = APRSHeardStore(db_path=db, history_days=0)
    now = utc_now()
    for days in (40, 31, 29, 1):
        store.record(parse_aprs_is_line(f"N{days}ABC>APRS:>old {days}"), received_at=now - timedelta(days=days))
    assert sqlite3.connect(db).execute("select count(*) from packets").fetchone()[0] == 4

    store.history_days = 30
    assert store.prune(now=now) == 2
    left = [r[0] for r in sqlite3.connect(db).execute("select source from packets order by id")]
    assert left == ["N29ABC", "N1ABC"]

    # A restart prunes too, and history_days = 0 keeps everything.
    assert APRSHeardStore(db_path=db, history_days=0).prune(now=now + timedelta(days=60)) == 0
    APRSHeardStore(db_path=db, history_days=7)
    assert sqlite3.connect(db).execute("select count(*) from packets").fetchone()[0] == 1


def test_history_days_loads_saves_and_updates(tmp_path):
    from pyaprs.config import load_config, save_config, update_config_from_dict

    p = tmp_path / "pyaprs.toml"
    p.write_text("[web]\nhistory_days = 14\n")
    cfg = load_config(p)
    assert cfg.web.history_days == 14
    update_config_from_dict(cfg, {"web": {"history_days": "45"}})
    save_config(p, cfg)
    assert load_config(p).web.history_days == 45
