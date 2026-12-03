"""Automatic/manual capture backend selection."""

from __future__ import annotations

from perflens.qml_capture import _select_backend


def test_manual_modes_are_respected() -> None:
    assert _select_backend("presentmon") == "presentmon"
    assert _select_backend("rtss") == "rtss"


def test_auto_stays_presentmon_and_never_picks_rtss() -> None:
    """Auto must not silently switch to the lower-reliability RTSS fallback."""

    assert _select_backend("auto") == "presentmon"
    assert _select_backend("") == "presentmon"
    assert _select_backend("unknown") == "presentmon"
