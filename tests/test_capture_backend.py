"""Automatic PresentMon/RTSS backend selection."""

from __future__ import annotations

from perflens.qml_capture import _select_backend


def test_manual_modes_are_respected() -> None:
    assert _select_backend("presentmon", elevated=True, rtss_available=True, anticheat=True) == "presentmon"
    assert _select_backend("rtss", elevated=True, rtss_available=False, anticheat=False) == "rtss"


def test_auto_prefers_presentmon_when_elevated_without_anticheat() -> None:
    assert _select_backend("auto", elevated=True, rtss_available=True, anticheat=False) == "presentmon"


def test_auto_uses_rtss_without_elevation_or_with_anticheat() -> None:
    assert _select_backend("auto", elevated=False, rtss_available=True, anticheat=False) == "rtss"
    assert _select_backend("auto", elevated=True, rtss_available=True, anticheat=True) == "rtss"


def test_auto_falls_back_to_presentmon_when_rtss_is_missing() -> None:
    assert _select_backend("auto", elevated=True, rtss_available=False, anticheat=True) == "presentmon"
