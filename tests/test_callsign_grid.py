from __future__ import annotations

import pytest

from pyreporter.callsign import is_valid_callsign, normalize_callsign
from pyreporter.grid import grid_from_latlon, latlon_from_grid


def test_callsign_validation_accepts_ham_calls_and_sysop_pseudo_call():
    assert normalize_callsign("ai3i-10") == "AI3I-10"
    assert normalize_callsign("SYSOP", allow_pseudo=True) == "SYSOP"
    assert is_valid_callsign("N0CALL-15")


def test_callsign_validation_rejects_bad_values():
    for value in ("", "bad call", "AI3I-99", "SYSOP"):
        with pytest.raises(ValueError):
            normalize_callsign(value)


def test_grid_from_latlon_and_center_round_trip():
    grid = grid_from_latlon(40.0, -75.0)
    lat, lon = latlon_from_grid(grid)

    assert grid == "FN20ma"
    assert 39.9 < lat < 40.1
    assert -75.1 < lon < -74.9


def test_grid_rejects_invalid_values():
    with pytest.raises(ValueError):
        grid_from_latlon(100.0, -75.0)
    with pytest.raises(ValueError):
        latlon_from_grid("BAD")
