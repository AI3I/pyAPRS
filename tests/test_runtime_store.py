from __future__ import annotations

from pyreporter.aprs import parse_info
from pyreporter.ax25.frame import AX25Address, AX25Frame
from pyreporter.config import KissConfig
from pyreporter.runtime import KissTCPReceiver, aprs_is_passcode, parse_aprs_is_line
from pyreporter.store import APRSHeardStore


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
        info=b">pyReporter test",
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
        info=b">pyReporter test",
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
