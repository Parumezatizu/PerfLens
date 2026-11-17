"""QML shell shared by the Shapes and Canvas benchmark drivers."""

import sys
import time

# NOTE: importing QtQuick up front loads Qt6Quick.dll into the process.
# Without it, QLibrary cannot resolve QML plugins (the altered DLL search
# path does not cover the PySide6 directory).  Keep this import first.
from PySide6 import QtQuick as _QtQuick  # noqa: F401
from PySide6.QtCore import QObject, Property, Signal
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication


class BenchBridge(QObject):
    """Exposes flat float arrays; QML builds the drawing primitives."""

    def __init__(self, xs: list, ys: list, spikes_x: list, spikes_y: list):
        super().__init__()
        self._xs = xs
        self._ys = ys
        self._spikes_x = spikes_x
        self._spikes_y = spikes_y

    def _get_xs(self):
        return self._xs

    def _get_ys(self):
        return self._ys

    def _get_spikes_x(self):
        return self._spikes_x

    def _get_spikes_y(self):
        return self._spikes_y

    xs = Property("QVariantList", _get_xs, constant=True)
    ys = Property("QVariantList", _get_ys, constant=True)
    spikes_x = Property("QVariantList", _get_spikes_x, constant=True)
    spikes_y = Property("QVariantList", _get_spikes_y, constant=True)


def run_qml(qml_path: str, xs, ys, spikes_x, spikes_y, png_path: str, frames: int):
    """Load QML offscreen, render N frames, return per-frame render ms list."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # The QML disk cache can poison plugin resolution after a killed run;
    # benchmarks must be deterministic, so always compile QML fresh.
    os.environ["QML_DISABLE_DISK_CACHE"] = "1"
    # The caller owns the single QApplication for the process.
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("a QApplication must exist before loading QML")
    engine = QQmlApplicationEngine()
    engine = QQmlApplicationEngine()
    bridge = BenchBridge(list(xs), list(ys), list(spikes_x), list(spikes_y))
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(qml_path)
    if not engine.rootObjects():
        raise RuntimeError("QML failed to load: " + qml_path)
    root = engine.rootObjects()[0]
    try:
        from PySide6.QtQuick import QQuickWindow

        window = root if isinstance(root, QQuickWindow) else None
        if window is None:
            for child in root.findChildren(QQuickWindow):
                window = child
                break
        if window is None:
            raise RuntimeError("no QQuickWindow found")
        window.setGeometry(0, 0, 1100, 500)
        window.show()
        app.processEvents()
        times = []
        for _ in range(frames):
            start = time.perf_counter()
            image = window.grabWindow()
            image.save(png_path)
            times.append((time.perf_counter() - start) * 1000.0)
        return times
    finally:
        try:
            root.deleteLater()
        except Exception:
            pass
