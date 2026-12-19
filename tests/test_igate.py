"""Igate: RF -> APRS-IS upload and APRS-IS -> RF message gating."""
from __future__ import annotations

import asyncio

from pyaprs.aprs import parse_ax25_ui
from pyaprs.ax25.frame import AX25Address, AX25Frame
from pyaprs.config import APRSISConfig, SafetyConfig
from pyaprs.igate import IGate
from pyaprs.runtime import APRSISReceiver, parse_aprs_is_line


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeTX:
    def __init__(self):
        self.sent = []

    async def send(self, packet):
        self.sent.append(packet)
        return {"ok": True}


def rf(src, info, path=(), used=0):
    reps = []
    for i, p in enumerate(path):
        a = AX25Address.parse(p)
        a.ch = i < used
        reps.append(a)
    frame = AX25Frame.ui(dest=AX25Address.parse("APRS"), src=AX25Address.parse(src),
                         repeaters=reps, info=info.encode())
    frame = AX25Frame.decode(frame.encode())
    return frame, parse_ax25_ui(frame)


def make(rf_to_is=True, messages=True, tx_ok=True):
    cfg = APRSISConfig(enabled=True, rf_to_is=rf_to_is, is_to_rf_messages=messages)
    clock, tx, lines = Clock(), FakeTX(), []
    gate = IGate(cfg, SafetyConfig(rf_transmit_enabled=tx_ok), "AI3I-10", tx, clock=clock)
    gate.attach_aprs_is(lines.append)
    return gate, clock, tx, lines


def test_upload_marks_last_used_digi_and_adds_qar():
    gate, _, _, lines = make()
    gate.on_rf_frame(*rf("N3ABC-9", "!4000.00N/07900.00W>hi", ("W3DIG", "WIDE2-1"), used=1))
    assert lines == ["N3ABC-9>APRS,W3DIG*,WIDE2-1,qAR,AI3I-10:!4000.00N/07900.00W>hi"]


def test_upload_skips_nogate_third_party_queries_and_duplicates():
    gate, clock, _, lines = make()
    gate.on_rf_frame(*rf("N3ABC", ">x", ("NOGATE",)))
    gate.on_rf_frame(*rf("N3ABC", "}W1AW>APRS,TCPIP,K1ABC*:>y"))
    gate.on_rf_frame(*rf("N3ABC", "?APRS?"))
    gate.on_rf_frame(*rf("N3ABC", ">same"))
    gate.on_rf_frame(*rf("N3ABC", ">same", ("W3DIG", "WIDE2-1"), used=1))
    assert len(lines) == 1
    clock.t += 31
    gate.on_rf_frame(*rf("N3ABC", ">same"))
    assert len(lines) == 2


def test_upload_off_or_unverified_sends_nothing():
    gate, _, _, lines = make(rf_to_is=False)
    gate.on_rf_frame(*rf("N3ABC", ">x"))
    gate2, _, _, lines2 = make()
    gate2.attach_aprs_is(None)
    gate2.on_rf_frame(*rf("N3ABC", ">x"))
    assert lines == [] and lines2 == []


async def test_message_gated_to_nearby_station_as_third_party():
    gate, _, tx, _ = make()
    gate.on_rf_frame(*rf("N3ABC-7", ">here"))
    out = gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*,qAC,T2X::N3ABC-7  :hello{12"))
    await asyncio.sleep(0)
    assert out is not None and tx.sent == [out]
    assert out.source == "AI3I-10" and out.path == ()
    assert out.info == "}W1AW>APRS,TCPIP,AI3I-10*::N3ABC-7  :hello{12"


async def test_failed_rf_send_does_not_count_or_suppress_retry():
    gate, _, tx, _ = make()
    async def fail(_packet):
        return {"ok": False, "error": "link down"}
    tx.send = fail
    gate.on_rf_frame(*rf("N3ABC", ">here"))
    line = "W1AW>APRS,TCPIP*::N3ABC    :hi{1"
    assert gate.on_is_packet(parse_aprs_is_line(line)) is not None
    await asyncio.sleep(0)
    assert gate.stats["gated_to_rf"] == 0
    assert gate.on_is_packet(parse_aprs_is_line(line)) is not None


async def test_message_via_digi_uses_wide1_and_hop_limit_applies():
    gate, _, tx, _ = make()
    gate.on_rf_frame(*rf("N3ABC", ">far", ("W3DIG", "WIDE2-1"), used=1))
    out = gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :hi{1"))
    assert out.path == ("WIDE1-1",)
    gate.on_rf_frame(*rf("K3FAR", ">far", ("D1", "D2", "D3"), used=3))
    assert gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::K3FAR    :hi{2")) is None
    await asyncio.sleep(0)


async def test_message_not_gated_when_rules_say_no():
    gate, clock, _, _ = make()
    assert gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::NOTHERE  :hi{1")) is None
    gate.on_rf_frame(*rf("N3ABC", ">here"))
    gate.on_rf_frame(*rf("W3LOC", ">local sender"))
    assert gate.on_is_packet(parse_aprs_is_line("W3LOC>APRS,TCPIP*::N3ABC    :hi{1")) is None
    assert gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*:>status")) is None
    clock.t += 31 * 60
    assert gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :hi{1")) is None
    off, _, _, _ = make(tx_ok=False)
    off.on_rf_frame(*rf("N3ABC", ">here"))
    assert off.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :hi{1")) is None


async def test_message_duplicates_and_rate_limit():
    gate, _, tx, _ = make()
    gate.on_rf_frame(*rf("N3ABC", ">here"))
    line = "W1AW>APRS,TCPIP*::N3ABC    :hi{1"
    assert gate.on_is_packet(parse_aprs_is_line(line)) is not None
    assert gate.on_is_packet(parse_aprs_is_line(line)) is None
    for n in range(2, 10):
        gate.on_is_packet(parse_aprs_is_line(f"W1AW>APRS,TCPIP*::N3ABC    :hi{{{n}"))
    await asyncio.sleep(0)
    assert len(tx.sent) == 6 and gate.stats["rate_limited"] >= 1


def test_aprs_is_login_response_controls_uploading():
    cfg = APRSISConfig(enabled=True, rf_to_is=True)
    gate, _, _, _ = make()
    gate.attach_aprs_is(None)
    rx = APRSISReceiver(cfg, store=None, login_call="AI3I-10", igate=gate)
    rx._handle_line("# logresp AI3I-10 unverified, server T2TEST")
    assert gate.status()["aprs_is_connected"] is False
    rx._handle_line("# logresp AI3I-10 verified, server T2TEST")
    assert gate.status()["aprs_is_connected"] is True


async def test_sender_position_follows_gated_message_once():
    gate, clock, tx, _ = make()
    gate.on_rf_frame(*rf("N3ABC", ">here"))
    gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*:!4140.00N/07240.00W-home"))
    gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :hi{1"))
    await asyncio.sleep(0)
    assert [p.info for p in tx.sent] == [
        "}W1AW>APRS,TCPIP,AI3I-10*::N3ABC    :hi{1",
        "}W1AW>APRS,TCPIP,AI3I-10*:!4140.00N/07240.00W-home",
    ]
    clock.t += 60
    gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :again{2"))
    await asyncio.sleep(0)
    assert len(tx.sent) == 3, "position not repeated within 30 min"


async def test_no_position_without_a_recent_one():
    gate, clock, tx, _ = make()
    gate.on_rf_frame(*rf("N3ABC", ">here"))
    gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*:!4140.00N/07240.00W-home"))
    clock.t += 2 * 3600
    gate.on_rf_frame(*rf("N3ABC", ">still here"))
    gate.on_is_packet(parse_aprs_is_line("W1AW>APRS,TCPIP*::N3ABC    :hi{1"))
    await asyncio.sleep(0)
    assert len(tx.sent) == 1, "stale position not sent"
