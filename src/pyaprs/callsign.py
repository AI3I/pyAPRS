"""Callsign validation helpers."""
from __future__ import annotations

import re

_CALL_RE = re.compile(r"^[A-Z0-9]{1,3}[0-9][A-Z]{1,4}(?:-[0-9]{1,2})?$")
_PSEUDO_CALLS = {"SYSOP"}


def normalize_callsign(value: str, *, allow_pseudo: bool = False) -> str:
    call = value.strip().upper()
    if not is_valid_callsign(call, allow_pseudo=allow_pseudo):
        raise ValueError("invalid callsign")
    return call


def is_valid_callsign(value: str, *, allow_pseudo: bool = False) -> bool:
    call = value.strip().upper()
    if allow_pseudo and call in _PSEUDO_CALLS:
        return True
    if not _CALL_RE.match(call):
        return False
    if "-" in call:
        _root, ssid = call.rsplit("-", 1)
        return 0 <= int(ssid) <= 15
    return True
