"""StartHotkeyBridge: off-Windows behaviour and capture routing."""

from __future__ import annotations

import types

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import Property, QObject, Slot
from PySide6.QtTest import QTest

from perflens.qml_hotkeys import StartHotkeyBridge
from perflens.qml_settings import SettingsBridge


class _FakeCaptureObject(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.started = 0
        self._state = "idle"

    @Property(str, constant=True)
    def state(self) -> str:
        return self._state

    @Slot()
    def start(self) -> None:
        self.started += 1


class _FakeCapture:
    def __init__(self) -> None:
        self.qobject = _FakeCaptureObject()


def _bridge(tmp_path):
    settings = SettingsBridge(tmp_path / "settings.json")
    capture = _FakeCapture()
    games = types.SimpleNamespace(selected_identity=object())
    hotkeys = StartHotkeyBridge(games, capture, settings)
    return hotkeys, capture, games, settings


def test_start_hotkey_is_inert_off_windows(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    hotkeys, capture, games, settings = _bridge(tmp_path)

    assert hotkeys.start() is False
    assert hotkeys.qobject.property("active") is False
    assert hotkeys.qobject.property("enabled") is True
    hotkeys.shutdown()


def test_trigger_starts_only_when_idle_and_selected(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    hotkeys, capture, games, settings = _bridge(tmp_path)

    hotkeys.qobject._handle()
    assert capture.qobject.started == 1

    capture.qobject._state = "capturing"
    hotkeys.qobject._handle()
    assert capture.qobject.started == 1

    capture.qobject._state = "idle"
    games.selected_identity = None
    restores = []
    hotkeys.qobject.restoreRequested.connect(lambda: restores.append(True))
    hotkeys.qobject._handle()
    assert capture.qobject.started == 1
    assert restores == [True]
    hotkeys.shutdown()


def test_disabled_start_hotkey_does_not_start(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    hotkeys, capture, games, settings = _bridge(tmp_path)

    settings.qobject.setStartHotkeyEnabled(False)
    hotkeys.qobject._handle()
    assert capture.qobject.started == 0
    assert hotkeys.qobject.property("enabled") is False
    hotkeys.shutdown()


def test_hotkey_change_reloads_without_error(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    hotkeys, capture, games, settings = _bridge(tmp_path)

    hotkeys.start()
    settings.qobject.setStartHotkey("ctrl+alt+k")
    QTest.qWait(10)

    assert settings.qobject.property("startHotkeyLabel") == "Ctrl + Alt + K"
    hotkeys.shutdown()
