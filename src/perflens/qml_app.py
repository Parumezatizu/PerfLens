"""QML desktop frontend entry point (PySide6 + Qt Quick).

Runs independently of the Tk/DPG entry points.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtQml import QQmlApplicationEngine

    from .qml_bridge import ResultsBridge

QML_DIR = Path(__file__).resolve().parents[2] / "qml"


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


def _register_chart() -> None:
    from PySide6.QtCore import QPointF, Qt, Slot
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickPaintedItem

    class FrameTimeChart(QQuickPaintedItem):
        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self._trace = QPainterPath()
            self._markers: tuple[QPointF, ...] = ()
            self._has_data = False
            self._first = QPointF()
            self._line_pen = QPen(QColor("#65d6c4"), 1.5)
            self._spike_pen = QPen(QColor("#ff747e"), 5)
            self._line_pen.setCosmetic(True)
            self._spike_pen.setCosmetic(True)
            self._spike_pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        @Slot("QVariantList", "QVariantList", "QVariantList", "QVariantList", float, float, float)
        def set_series(self, xs, ys, spikes_x, spikes_y, start, end, ymax) -> None:
            # Build a new normalized snapshot on the GUI thread. paint() only
            # reads it while Qt Quick synchronizes with the render thread.
            self._trace = QPainterPath()
            self._markers = ()
            self._has_data = bool(xs) and end > start
            if self._has_data:
                span = end - start

                def point(x, y):
                    return QPointF((x - start) / span, 1.0 - y / ymax)

                self._first = point(xs[0], ys[0])
                self._trace.moveTo(self._first)
                for i in range(1, len(xs)):
                    self._trace.lineTo(point(xs[i], ys[i]))
                self._markers = tuple(point(x, y) for x, y in zip(spikes_x, spikes_y))
            self.update()

        def paint(self, painter: QPainter) -> None:
            width, height = self.width(), self.height()
            painter.fillRect(self.contentsBoundingRect(), QColor("#0a1324"))
            if width <= 1 or height <= 8:
                return
            painter.setPen(QPen(QColor("#223450"), 1))
            for fraction in (0.25, 0.5, 0.75):
                painter.drawLine(QPointF(0, height * fraction), QPointF(width, height * fraction))
            if not self._has_data:
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(0, 4)
            painter.scale(width - 1, height - 8)
            painter.setPen(self._line_pen)
            # Cosmetic pens keep width in device units under plot scaling.
            painter.drawPath(self._trace)
            painter.drawPoint(self._first)
            if self._markers:
                painter.setPen(self._spike_pen)
                painter.drawPoints(self._markers)

    qmlRegisterType(FrameTimeChart, "PerfLens", 1, 0, "FrameTimeChart")


def _preload_qt_dlls() -> None:
    """Preload QML-side Qt DLLs so QLibrary can resolve QML plugins.

    Some Qt plugins under PySide6/qml link Qt DLLs that have no Python
    binding (e.g. Qt6QuickControls2Basic/Fusion styles, Dialogs impl).
    QLibrary loads plugins with a search path that does not cover the
    PySide6 directory, so those dependencies fail unless already resident
    in the process (measured 0.35 s for 52 DLLs on real hardware).
    Failures are ignored: an unused module simply stays unloaded.
    """

    import ctypes
    import os

    from PySide6 import __file__ as _pyside_init

    directory = os.path.dirname(os.path.abspath(_pyside_init))
    for name in sorted(os.listdir(directory)):
        if name.startswith(("Qt6Qml", "Qt6Quick")) and name.endswith(".dll"):
            try:
                ctypes.WinDLL(os.path.join(directory, name))
            except OSError:
                continue


def _create_engine(bridge: PerfLensBridge, results: ResultsBridge) -> QQmlApplicationEngine:
    from PySide6.QtQml import QQmlApplicationEngine
    # Import bindings before the Qt Quick Controls/Dialogs QML plugins load.
    from PySide6 import QtQuickControls2  # noqa: F401

    _preload_qt_dlls()

    _register_chart()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge.qobject)
    engine.rootContext().setContextProperty("results", results.qobject)
    engine.load(_qml_url("main.qml"))
    return engine


def run_qml_gui() -> int:
    """Start the independent QML desktop UI and return its exit code."""

    from PySide6.QtGui import QGuiApplication

    from .qml_bridge import ResultsBridge

    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("PerfLens")
    app.setOrganizationName("parumezatizu")
    bridge, results = PerfLensBridge(), ResultsBridge()
    engine = _create_engine(bridge, results)
    if not engine.rootObjects():
        print("QMLの読み込みに失敗しました", file=sys.stderr)
        return 1
    try:
        return app.exec()
    finally:
        results.wait_for_load()
        del engine


if __name__ == "__main__":
    raise SystemExit(run_qml_gui())
