"""Conservative APRS RF policy helpers."""
from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic

from .aprs import APRSPacket
from .config import DigipeaterConfig


@dataclass(slots=True)
class DigipeatDecision:
    allow: bool
    reason: str
    path: tuple[str, ...] = ()


@dataclass(slots=True)
class DigipeaterPolicy:
    cfg: DigipeaterConfig
    node_call: str
    _recent: dict[str, float] = field(default_factory=dict)

    def evaluate(self, packet: APRSPacket) -> DigipeatDecision:
        if not self.cfg.enabled:
            return DigipeatDecision(False, "digipeater disabled")
        if not _call_allowed(packet.source, self.cfg.callsign_allow, self.cfg.callsign_deny):
            return DigipeatDecision(False, "callsign blocked")
        key = f"{packet.source}>{packet.destination}:{packet.info}"
        now = monotonic()
        last = self._recent.get(key)
        if last is not None and now - last < self.cfg.anti_flood_seconds:
            return DigipeatDecision(False, "duplicate suppressed")
        path = _rewrite_path(packet.path, self.cfg, self.node_call)
        if path is None:
            return DigipeatDecision(False, "no usable digipeat path")
        self._recent[key] = now
        return DigipeatDecision(True, "digipeat allowed", path)


def _call_allowed(source: str, allow: str, deny: str) -> bool:
    root = source.upper().split("-", 1)[0]
    denied = {item.strip().upper() for item in deny.split(",") if item.strip()}
    if root in denied or source.upper() in denied:
        return False
    allowed = {item.strip().upper() for item in allow.split(",") if item.strip()}
    return not allowed or root in allowed or source.upper() in allowed


def _rewrite_path(
    path: tuple[str, ...],
    cfg: DigipeaterConfig,
    node_call: str,
) -> tuple[str, ...] | None:
    rewritten = list(path)
    for idx, item in enumerate(rewritten):
        call = item.upper()
        if call.endswith("*"):
            continue
        if cfg.alias and call == cfg.alias.upper():
            rewritten[idx] = f"{node_call.upper()}*"
            return tuple(rewritten)
        if cfg.wide1_1 and call == "WIDE1-1":
            rewritten[idx:idx + 1] = [f"{node_call.upper()}*", "WIDE1*"]
            return tuple(rewritten)
        if cfg.widen_n and call.startswith("WIDE") and "-" in call:
            prefix, hops_text = call.split("-", 1)
            try:
                total = int(prefix.removeprefix("WIDE"))
                remaining = int(hops_text)
            except ValueError:
                continue
            if remaining <= 0 or total > cfg.max_hops:
                continue
            replacement = [f"{node_call.upper()}*"]
            if remaining > 1:
                replacement.append(f"WIDE{total}-{remaining - 1}")
            rewritten[idx:idx + 1] = replacement
            return tuple(rewritten)
    return None
