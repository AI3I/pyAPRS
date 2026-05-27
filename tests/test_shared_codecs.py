from __future__ import annotations

from pyreporter.ax25.frame import AX25Address, AX25Frame, FrameType
from pyreporter.ax25.hdlc import append_fcs, verify_fcs
from pyreporter.transport.kiss import decode_stream, encode


def test_ax25_ui_roundtrip():
    frame = AX25Frame.ui(
        dest=AX25Address.parse("APRS"),
        src=AX25Address.parse("AI3I-7"),
        info=b">pyReporter test",
    )

    decoded = AX25Frame.decode(frame.encode())

    assert decoded.frame_type is FrameType.UI
    assert str(decoded.src) == "AI3I-7"
    assert decoded.info == b">pyReporter test"


def test_kiss_roundtrip():
    payload = b"\x00\xdb\xc0data"
    buf = bytearray(encode(payload, port=2))

    frames = list(decode_stream(buf))

    assert frames == [(2, 0, payload)]
    assert buf == bytearray()


def test_hdlc_fcs_roundtrip():
    payload = b"packet"
    frame = append_fcs(payload)

    assert verify_fcs(frame)
