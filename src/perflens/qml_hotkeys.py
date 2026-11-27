"""Start-measurement hotkey for the Qt Quick frontend.

The start hotkey is registered while the app is idle; the stop hotkey stays
owned by the capture bridge and is only active during a capture.  Callbacks
from the Windows listener are marshalled onto the GUI thread with a queued
signal before they touch the bridges.
"""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import Property, QObject, Qt, Signal

from .hotkeys import WindowsHotkeyListener


class StartHotkeyBridge:
    """Register the configured start hotkey and route it to a capture."""

    class _Bridge(QObject):
        triggered = Signal()
        restoreRequested = Signal()
        stateChanged = Signal()

        def __init__(self, games: Any, capture: Any, settings: Any) -> None:
            super().__init__()
            self._games = games
            self._capture = capture
            self._settings = settings
            self._listener: WindowsHotkeyListener | None = None
            self._active = False
            self.triggered.connect(self._handle, Qt.ConnectionType.QueuedConnection)
            try:
                settings.qobject.startHotkeyChanged.connect(self._reload)
            except (AttributeError, RuntimeError):
                pass

        @Property(bool, notify=stateChanged)
        def active(self) -> bool:
            return self._active

        @Property(bool, notify=stateChanged)
        def enabled(self) -> bool:
            return bool(self._settings.qobject.property("startHotkeyEnabled"))

        def _fire(self) -> None:
            self.triggered.emit()

        def _handle(self) -> None:
            if not self.enabled:
                return
            state = self._capture.qobject.property("state")
            if state not in {"idle", "done", "error"}:
                return
            if self._games.selected_identity is None:
                self.restoreRequested.emit()
                return
            try:
                self._capture.qobject.start()
            except Exception:
                pass

        def _reload(self) -> None:
            self.stop()
            self.start()

        def start(self) -> bool:
            if sys.platform != "win32":
                self.stop()
                return False
            if not self.enabled:
                self.stop()
                return False
            text = self._settings.qobject.property("startHotkey")
            listener = WindowsHotkeyListener()
            try:
                listener.add(1, str(text), self._fire)
            except (ValueError, TypeError):
                return False
            results = listener.start()
            self._listener = listener
            active = bool(results.get(1))
            if active != self._active:
                self._active = active
                self.stateChanged.emit()
            return active

        def stop(self) -> None:
            if self._listener is not None:
                self._listener.stop()
                self._listener = None
            if self._active:
                self._active = False
                self.stateChanged.emit()

        def shutdown(self) -> None:
            self.stop()

    def __init__(self, games: Any, capture: Any, settings: Any) -> None:
        self._bridge = self._Bridge(games, capture, settings)

    @property
    def qobject(self) -> Any:
        return self._bridge

    def start(self) -> bool:
        return self._bridge.start()

    def shutdown(self) -> None:
        self._bridge.shutdown()
