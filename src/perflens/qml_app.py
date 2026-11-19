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
                self._status = "CSVを開けます"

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
    from PySide6.QtCore import QPointF, Property, Qt, Slot
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickPaintedItem

    class FrameTimeChart(QQuickPaintedItem):
        _plot_inset = 8
        plotInset = Property(int, lambda self: self._plot_inset, constant=True)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self._trace = QPainterPath()
            self._markers: tuple[QPointF, ...] = ()
            self._has_data = False
            self._first = QPointF()
            self._line_pen = QPen(QColor("#65d6c4"), 1.5)
            self._grid_pen = QPen(QColor("#20314a"), 1)
            self._axis_pen = QPen(QColor("#405570"), 1)
            self._spike_halo_pen = QPen(QColor("#281a2a"), 8)
            self._spike_pen = QPen(QColor("#ff747e"), 4.5)
            self._line_pen.setCosmetic(True)
            for pen in (self._spike_halo_pen, self._spike_pen):
                pen.setCosmetic(True)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)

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
            inset = self._plot_inset
            plot_height = height - 2 * inset
            painter.fillRect(self.contentsBoundingRect(), QColor("#0d182a"))
            if width <= 1 or plot_height <= 0:
                return
            painter.setPen(self._grid_pen)
            for fraction in (0.0, 0.25, 0.5, 0.75, 1.0):
                x = (width - 1) * fraction
                painter.drawLine(QPointF(x, inset), QPointF(x, height - inset))
            for fraction in (0.0, 0.25, 0.5, 0.75):
                y = inset + plot_height * fraction
                painter.drawLine(QPointF(0, y), QPointF(width - 1, y))
            painter.setPen(self._axis_pen)
            painter.drawLine(QPointF(0, height - inset), QPointF(width - 1, height - inset))
            if not self._has_data:
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(0, inset)
            painter.scale(width - 1, plot_height)
            painter.setPen(self._line_pen)
            # Cosmetic pens keep width in device units under plot scaling.
            painter.drawPath(self._trace)
            painter.drawPoint(self._first)
            if self._markers:
                painter.setPen(self._spike_halo_pen)
                painter.drawPoints(self._markers)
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


def _configure_qml_theme() -> None:
    from PySide6.QtGui import QColor, QGuiApplication, QPalette
    from PySide6.QtQuickControls2 import QQuickStyle

    # Basic consumes the QML palette, including the FileDialog sidebar text
    # that Fusion leaves black in Qt 6.10.
    QQuickStyle.setStyle("Basic")
    palette = QPalette()
    role = QPalette.ColorRole
    colors = {
        role.Window: "#0d1526",
        role.WindowText: "#e5edf9",
        role.Base: "#101b2f",
        role.AlternateBase: "#16233b",
        role.Text: "#e5edf9",
        role.Button: "#243753",
        role.ButtonText: "#e5edf9",
        role.PlaceholderText: "#93a9c7",
        role.Highlight: "#2c615b",
        role.HighlightedText: "#e5edf9",
        role.Accent: "#65d6c4",
        role.Light: "#405570",
        role.Midlight: "#314766",
        role.Mid: "#405570",
        role.Dark: "#465d78",
        role.Shadow: "#080e1b",
    }
    for color_role, color in colors.items():
        palette.setColor(color_role, QColor(color))
    disabled = QPalette.ColorGroup.Disabled
    for text_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(disabled, text_role, QColor("#93a9c7"))
    palette.setColor(disabled, role.Button, QColor("#1a2941"))
    QGuiApplication.setPalette(palette)

    font = QGuiApplication.font()
    if sys.platform == "win32":
        font.setFamily("Yu Gothic UI")
    font.setPixelSize(14)
    QGuiApplication.setFont(font)


def _create_engine(bridge: PerfLensBridge, results: ResultsBridge) -> QQmlApplicationEngine:
    import os

    from PySide6.QtQml import QQmlApplicationEngine

    _preload_qt_dlls()
    _configure_qml_theme()

    _register_chart()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge.qobject)
    engine.rootContext().setContextProperty("results", results.qobject)
    # Visual-only opt-out: no change to page switching or chart input timing.
    engine.setInitialProperties({
        "animationsEnabled": os.environ.get("PERFLENS_REDUCED_MOTION") != "1",
    })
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
