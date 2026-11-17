"""QML desktop frontend entry point (PySide6 + Qt Quick).

Phase 2 scaffold: launches a dark themed window with navigation and a
results screen shell.  Heavy features (capture flow, history, compare)
attach in later steps behind the same bridge interface.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent.parent / "qml"


def _qml_url(name: str) -> str:
    return (QML_DIR / name).as_uri()


class PerfLensBridge:
    """Application state exposed to QML (plain data, no analysis logic)."""

    def __init__(self) -> None:
        from PySide6.QtCore import QObject, Property, Signal, Slot  # noqa: E402

        class _Bridge(QObject):
            screenChanged = Signal()
            statusChanged = Signal()

            def __init__(self) -> None:
                super().__init__()
                self._screen = "home"
                self._status = "準備中"

            def _get_screen(self) -> str:
                return self._screen

            def _set_screen(self, value: str) -> None:
                if value != self._screen:
                    self._screen = value
                    self.screenChanged.emit()

            @Slot(str)
            def show(self, name: str) -> None:
                self._set_screen(name)

            def _get_status(self) -> str:
                return self._status

            def _set_status(self, value: str) -> None:
                if value != self._status:
                    self._status = value
                    self.statusChanged.emit()

            screen = Property(str, _get_screen, _set_screen, notify=screenChanged)
            status = Property(str, _get_status, _set_status, notify=statusChanged)

        self._impl = _Bridge()

    @property
    def qobject(self):
        """The QObject to expose as the ``bridge`` context property."""

        return self._impl


def run_qml_gui() -> int:
    """Start the QML desktop UI. Returns the process exit code."""

    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine

    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("PerfLens")
    app.setOrganizationName("parumezatizu")
    engine = QQmlApplicationEngine()
    bridge = PerfLensBridge()
    engine.rootContext().setContextProperty("bridge", bridge.qobject)
    engine.load(_qml_url("main.qml"))
    if not engine.rootObjects():
        print("QMLの読み込みに失敗しました", file=sys.stderr)
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_qml_gui())
