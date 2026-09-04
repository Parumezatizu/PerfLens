from __future__ import annotations

import perflens.gui as gui


def test_process_focus_adapter_is_noop_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")

    assert gui._activate_process_window(1234) is False


def test_stop_hotkey_is_not_registered_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")
    hotkey = gui._WindowsStopHotkey(lambda: None)

    assert hotkey.start() is False
    assert hotkey.available is False
    hotkey.stop()
