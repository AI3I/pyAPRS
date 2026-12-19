"""APRS igate: RF -> APRS-IS upload and APRS-IS -> RF message gating.

Follows the usual igate rules (aprs-is.net "IGate Design"):

RF -> IS
  * Upload every APRS packet heard on RF, as ``SRC>DEST,PATH,qAR,IGATE:info``.
  * Never upload queries (``?``), third-party packets (``}``), or packets whose path
    carries NOGATE, RFONLY, TCPIP or TCPXX.
  * Drop a repeat of the same packet within 30 s (the same packet heard direct and
    then again via a digipeater).

IS -> RF (messages only)
  * Gate a message when its addressee was heard on RF within the window
    (default 30 min) and within the hop limit (default 2 digipeater hops), and its
    sender was NOT heard on RF in that window (a local sender is heard directly).
  * Send it as a third-party packet: ``IGATE>APRS:}SRC>DEST,TCPIP,IGATE*:info``,
    with no path when the addressee is heard direct, otherwise WIDE1-1.
  * After a gated message, also send the sender's latest APRS-IS position once
    (third-party), so the recipient's radio can show where it came from. At most
    once per sender per 30 min, and only positions seen in the last hour.
  * Drop duplicates within 30 s and send at most 6 gated packets a minute.
  * Requires "Allow this station to transmit"; RF -> IS never transmits.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Any, Callable

from .aprs import APRSPacket
from .ax25.frame import AX25Frame
from .config import APRSISConfig, SafetyConfig
from .packet import APRSOutboundPacket

LOG = logging.getLogger(__name__)

NO_GATE_PATH = {"NOGATE", "RFONLY", "TCPIP", "TCPXX"}
DUP_SECONDS = 30.0
MAX_RF_PER_MINUTE = 6
POSITION_MAX_AGE = 3600.0      # only relay a sender position seen this recently
POSITION_RESEND = 1800.0       # at most one courtesy position per sender per 30 min


class IGate:
    def __init__(
        self,
        cfg: APRSISConfig,
        safety: SafetyConfig,
        node_call: str,
        transmitter: Any = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cfg = cfg
        self._safety = safety
        self._call = node_call.upper()
        self._tx = transmitter
        self._clock = clock
        self._is_send: Callable[[str], None] | None = None
        self._rf_heard: dict[str, tuple[float, int]] = {}   # call -> (when, hops)
        self._recent_up: dict[tuple[str, str], float] = {}
        self._recent_down: dict[tuple[str, str, str], float] = {}
        self._rf_sends: deque[float] = deque()
        self._is_positions: dict[str, tuple[float, APRSPacket]] = {}   # sender -> latest IS position
        self._position_sent: dict[str, float] = {}
        self.stats = {"uploaded": 0, "gated_to_rf": 0, "positions_to_rf": 0,
                      "not_gated": 0, "rate_limited": 0}

    # --- wiring ---
    def attach_aprs_is(self, send_line: Callable[[str], None] | None) -> None:
        """Called by the APRS-IS connection when it connects (send fn) or drops (None)."""
        self._is_send = send_line

    def can_send_is(self) -> bool:
        return self._is_send is not None

    def send_is_line(self, line: str) -> bool:
        """Send our own packet (e.g. weather) straight to APRS-IS; False if not verified."""
        if self._is_send is None:
            return False
        self._is_send(line)
        return True

    def status(self) -> dict[str, Any]:
        now = self._clock()
        window = self._cfg.is_to_rf_window_minutes * 60
        return {
            **self.stats,
            "aprs_is_connected": self._is_send is not None,
            "rf_stations_in_window": sum(1 for t, _ in self._rf_heard.values() if now - t <= window),
        }

    # --- RF -> IS ---
    def on_rf_frame(self, frame: AX25Frame, packet: APRSPacket) -> None:
        now = self._clock()
        source = packet.source.upper()
        hops = sum(1 for r in frame.repeaters if r.ch)
        self._rf_heard[source] = (now, hops)
        self._expire(now)

        if not (self._cfg.enabled and self._cfg.rf_to_is) or self._is_send is None:
            return
        if source == self._call or not _rf_gateable(packet):
            return
        key = (source, packet.info)
        if now - self._recent_up.get(key, -1e9) < DUP_SECONDS:
            return
        self._recent_up[key] = now
        self._is_send(_is_line(frame, packet, self._call))
        self.stats["uploaded"] += 1

    # --- IS -> RF ---
    def on_is_packet(self, packet: APRSPacket) -> APRSOutboundPacket | None:
        """Gate an APRS-IS message to RF if the rules allow; returns what was sent."""
        if packet.latitude is not None and packet.category != "message":
            # Remember senders' positions (APRS-IS sends a message sender's position
            # to the igate along with the message) for the courtesy position below.
            self._is_positions[packet.source.upper()] = (self._clock(), packet)
            if len(self._is_positions) > 2000:
                cutoff = self._clock() - POSITION_MAX_AGE
                self._is_positions = {k: v for k, v in self._is_positions.items() if v[0] >= cutoff}
        if not (self._cfg.enabled and self._cfg.is_to_rf_messages
                and self._safety.rf_transmit_enabled and self._tx is not None):
            return None
        if packet.category != "message" or not packet.addressee:
            return None
        now = self._clock()
        self._expire(now)
        addressee = packet.addressee.strip().upper()
        source = packet.source.upper()
        heard = self._heard_recently(addressee, now)
        if heard is None or heard[1] > self._cfg.is_to_rf_max_hops:
            return None
        if self._heard_recently(source, now) is not None:
            return None   # sender is local on RF: the addressee hears it directly
        if source == self._call or any(p.upper().rstrip("*") in {"NOGATE", "TCPXX", "RFONLY"}
                                       for p in packet.path):
            return None
        key = (source, addressee, packet.info)
        if now - self._recent_down.get(key, -1e9) < DUP_SECONDS:
            return None
        while self._rf_sends and now - self._rf_sends[0] > 60:
            self._rf_sends.popleft()
        if len(self._rf_sends) >= MAX_RF_PER_MINUTE:
            self.stats["rate_limited"] += 1
            LOG.warning("igate: rate limit reached, not gating %s>%s", source, addressee)
            return None
        self._recent_down[key] = now
        self._rf_sends.append(now)

        path = () if heard[1] == 0 else ("WIDE1-1",)
        outbound = self._third_party(packet, path)
        courtesy = None
        pos = self._is_positions.get(source)
        if (pos and now - pos[0] <= POSITION_MAX_AGE
                and now - self._position_sent.get(source, -1e9) >= POSITION_RESEND
                and len(self._rf_sends) < MAX_RF_PER_MINUTE):
            self._position_sent[source] = now
            self._rf_sends.append(now)
            courtesy = self._third_party(pos[1], path)
        asyncio.get_running_loop().create_task(
            self._send_gated(outbound, courtesy, source, addressee, key, now)
        )
        return outbound

    async def _send_gated(
        self, outbound: APRSOutboundPacket, courtesy: APRSOutboundPacket | None,
        source: str, addressee: str, key: tuple[str, str, str], queued_at: float,
    ) -> None:
        try:
            result = await self._tx.send(outbound)
            if not result.get("ok"):
                raise OSError(result.get("error") or "KISS send failed")
        except Exception as exc:
            LOG.warning("igate: RF message to %s failed: %s", addressee, exc)
            if self._recent_down.get(key) == queued_at:
                del self._recent_down[key]
            if courtesy and self._position_sent.get(source) == queued_at:
                del self._position_sent[source]
            return
        self.stats["gated_to_rf"] += 1
        LOG.info("igate: gated message %s>%s to RF", source, addressee)
        if courtesy is None:
            return
        try:
            result = await self._tx.send(courtesy)
            if not result.get("ok"):
                raise OSError(result.get("error") or "KISS send failed")
        except Exception as exc:
            LOG.warning("igate: courtesy position of %s failed: %s", source, exc)
            if self._position_sent.get(source) == queued_at:
                del self._position_sent[source]
            return
        self.stats["positions_to_rf"] += 1
        LOG.info("igate: sent position of %s to RF after its message", source)

    def _third_party(self, packet: APRSPacket, path: tuple[str, ...]) -> APRSOutboundPacket:
        info = f"}}{packet.source.upper()}>{packet.destination.upper()},TCPIP,{self._call}*:{packet.info}"
        return APRSOutboundPacket(source=self._call, destination="APRS", path=path, info=info)

    # --- helpers ---
    def _heard_recently(self, call: str, now: float) -> tuple[float, int] | None:
        entry = self._rf_heard.get(call)
        if entry and now - entry[0] <= self._cfg.is_to_rf_window_minutes * 60:
            return entry
        return None

    def _expire(self, now: float) -> None:
        window = max(self._cfg.is_to_rf_window_minutes * 60, DUP_SECONDS)
        if len(self._rf_heard) > 2000:
            self._rf_heard = {k: v for k, v in self._rf_heard.items() if now - v[0] <= window}
        for table in (self._recent_up, self._recent_down):
            if len(table) > 500:
                for k in [k for k, t in table.items() if now - t > DUP_SECONDS]:
                    del table[k]


def _rf_gateable(packet: APRSPacket) -> bool:
    if not packet.info or packet.info[0] in "?}":
        return False
    return not any(p.upper().rstrip("*") in NO_GATE_PATH for p in packet.path)


def _is_line(frame: AX25Frame, packet: APRSPacket, igate_call: str) -> str:
    """SRC>DEST,PATH,qAR,IGATE:info, marking the last used digipeater with '*'."""
    last_used = max((i for i, r in enumerate(frame.repeaters) if r.ch), default=-1)
    path = [str(r).upper() + ("*" if i == last_used else "") for i, r in enumerate(frame.repeaters)]
    head = ",".join([packet.destination.upper(), *path, "qAR", igate_call])
    return f"{packet.source.upper()}>{head}:{packet.info}"
