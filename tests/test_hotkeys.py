"""Global hotkey parsing and off-Windows listener behaviour."""

from __future__ import annotations

import os

import pytest

from perflens.hotkeys import (
    MOD_CONTROL,
    MOD_SHIFT,
    HotkeyError,
    WindowsHotkeyListener,
    parse_hotkey,
)


def test_parse_control_shift_f11_has_expected_vk_and_label() -> None:
    hotkey = parse_hotkey("Ctrl+Shift+F11")

    assert hotkey.modifiers == MOD_CONTROL | MOD_SHIFT
    assert hotkey.vk == 0x7A
    assert hotkey.label == "Ctrl + Shift + F11"
    assert hotkey.canonical == "ctrl+shift+f11"


def test_parse_is_case_insensitive_and_accepts_aliases() -> None:
    assert parse_hotkey("control + alt + k").canonical == "ctrl+alt+k"
    assert parse_hotkey("windows+space").canonical == "win+space"
    assert parse_hotkey("ctrl+F24").canonical == "ctrl+f24"


def test_parse_rejects_missing_key_modifier_and_unknown_tokens() -> None:
    for value in ("", "F11", "Ctrl", "Ctrl+F25", "Shift+F11", "Ctrl+Shift+Nope", "Ctrl++K"):
        with pytest.raises(HotkeyError):
            parse_hotkey(value)


def test_listener_is_inert_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(os, "name", "posix")
    listener = WindowsHotkeyListener()
    hotkey = listener.add(1, "ctrl+shift+f11", lambda: None)

    assert hotkey.canonical == "ctrl+shift+f11"
    assert listener.start() == {1: False}
    assert listener.registered == {1: False}
    listener.stop()


def test_listener_rejects_duplicate_ids() -> None:
    listener = WindowsHotkeyListener()
    listener.add(1, "ctrl+alt+k", lambda: None)

    with pytest.raises(ValueError):
        listener.add(1, "ctrl+alt+j", lambda: None)
