from __future__ import annotations

from pyreporter.aprs import parse_info
from pyreporter.config import BeaconConfig, DigipeaterConfig, NodeConfig
from pyreporter.packet import build_position_beacon, build_status_packet, build_weather_packet
from pyreporter.policy import DigipeaterPolicy
from pyreporter.runtime import build_beacon_packet


def test_build_status_packet_as_ax25_ui_frame():
    packet = build_status_packet(source="ai3i-7", destination="aprs", path="WIDE1-1", text="hello")
    frame = packet.ax25_frame()

    assert packet.source == "AI3I-7"
    assert packet.info == ">hello"
    assert str(frame.src) == "AI3I-7"
    assert frame.info == b">hello"


def test_build_position_beacon_round_trips_through_parser():
    packet = build_position_beacon(
        source="AI3I-7",
        latitude=40.0,
        longitude=-75.0,
        path="WIDE1-1",
        comment="pyReporter",
    )
    parsed = parse_info(source=packet.source, destination=packet.destination, info=packet.info)

    assert parsed is not None
    assert parsed.latitude == 40.0
    assert parsed.longitude == -75.0
    assert parsed.comment == "pyReporter"


def test_build_weather_packet_round_trips_weather_fields():
    packet = build_weather_packet(
        source="WX1",
        wind_direction=180,
        wind_speed=6,
        wind_gust=12,
        temperature_f=68,
        humidity=99,
        pressure=1008.5,
    )
    parsed = parse_info(source=packet.source, destination=packet.destination, info=packet.info)

    assert parsed is not None
    assert parsed.weather["pressure"] == 1008.5


def test_build_beacon_packet_prefers_position_when_configured():
    node = NodeConfig(call="AI3I-7", latitude=40.0, longitude=-75.0)
    beacon = BeaconConfig(text=">node")

    packet = build_beacon_packet(node, beacon)

    assert packet.info == "!4000.00N/07500.00W>node"


def test_digipeater_policy_rewrites_wide1_once_and_suppresses_duplicate():
    cfg = DigipeaterConfig(enabled=True, wide1_1=True, anti_flood_seconds=30)
    policy = DigipeaterPolicy(cfg, "AI3I-10")
    packet = parse_info(
        source="N0CALL-9",
        destination="APRS",
        path=("WIDE1-1",),
        info=">hello",
    )
    assert packet is not None

    first = policy.evaluate(packet)
    second = policy.evaluate(packet)

    assert first.allow is True
    assert first.path == ("AI3I-10*", "WIDE1*")
    assert second.allow is False
    assert second.reason == "duplicate suppressed"
