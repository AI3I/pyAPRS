from __future__ import annotations

from pyreporter.aprs import parse_ax25_ui, parse_info
from pyreporter.ax25.frame import AX25Address, AX25Frame


def test_parse_status_packet():
    packet = parse_info(
        source="ai3i-7",
        destination="aprs",
        path=("WIDE1-1",),
        info=">hello aprs",
    )

    assert packet is not None
    assert packet.source == "AI3I-7"
    assert packet.destination == "APRS"
    assert packet.category == "status"
    assert packet.text == "hello aprs"


def test_parse_message_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=":N0CALL   :hello",
    )

    assert packet is not None
    assert packet.category == "message"
    assert packet.addressee == "N0CALL"
    assert packet.text == "hello"


def test_parse_ax25_ui_packet():
    frame = AX25Frame.ui(
        dest=AX25Address.parse("APRS"),
        src=AX25Address.parse("AI3I-7"),
        info=b">pyReporter test",
        repeaters=[AX25Address.parse("WIDE1-1")],
    )

    packet = parse_ax25_ui(frame)

    assert packet is not None
    assert packet.source == "AI3I-7"
    assert packet.path == ("WIDE1-1",)
    assert packet.category == "status"


def test_empty_info_is_not_aprs():
    assert parse_info(source="AI3I", destination="APRS", info="") is None
