"""Benchmark runner: identical decimated data into 4 chart candidates.

Each driver prints one JSON line:
{"candidate", "n", "decimate_ms", "update_ms", "render_ms_p50", png, error}
Timings are medians of repeated runs. Offscreen software rendering is NOT
representative of GPU speed; render_ms is a relative smoke signal only.
The decisive numbers are decimate_ms + update_ms (per-pan CPU cost on the
interactive session) plus correctness (spikes kept) and integration facts.
"""

import json
import os
import statistics
import ctypes as _ctypes
import os as _os
import sys
import time
import traceback

def _preload_qt_dlls():
    base = __import__("os").path.join(__import__("os").path.dirname(__import__("PySide6").__file__))
    for name in ("Qt6Quick.dll", "Qt6QuickShapes.dll", "Qt6Qml.dll", "Qt6QmlModels.dll"):
        try:
            _ctypes.WinDLL(__import__("os").path.join(base, name))
        except OSError:
            pass
_preload_qt_dlls()

from PySide6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QML_DISABLE_DISK_CACHE"] = "1"
_APP = QApplication.instance() or QApplication([])

from perflens.qml_lod import decimate_min_max  # noqa: E402  (bench copy; unit-tested separately)

def nonbg_ratio(image, bg=(13, 21, 38), stride=7):
    """Fraction of sampled pixels differing from the background color."""
    try:
        from PySide6.QtGui import QColor
    except Exception:
        return None
    w, h = image.width(), image.height()
    if w <= 0 or h <= 0:
        return 0.0
    other = total = 0
    for y in range(0, h, stride):
        for x in range(0, w, stride):
            total += 1
            pixel = QColor(image.pixel(x, y))
            if abs(pixel.red() - bg[0]) + abs(pixel.green() - bg[1]) + abs(pixel.blue() - bg[2]) > 30:
                other += 1
    return round(other / max(1, total), 4)


def verify_png(path: str):
    """Reload a saved screenshot and measure the non-background fraction."""
    try:
        from PySide6.QtGui import QImage

        image = QImage(path)
        if image.isNull():
            return {"png_ok": False, "nonbg_ratio": 0.0}
        return {"png_ok": True, "nonbg_ratio": nonbg_ratio(image)}
    except Exception:
        return {"png_ok": False, "nonbg_ratio": 0.0}


HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

SIZES = (5000, 20000, 100000)
FRAMES = 15
THRESHOLD = 30.0


def load_series(n):
    from common import make_series, spike_indices  # noqa: E402

    times, values = make_series(n)
    spikes = spike_indices(values, THRESHOLD)
    return times, values, spikes


def time_decimate(times, values, repeats=5):
    best = None
    for _ in range(repeats):
        start = time.perf_counter()
        out = decimate_min_max(times, values, 2000)
        elapsed = (time.perf_counter() - start) * 1000.0
        best = elapsed if best is None else min(best, elapsed)
    return best, out


def emit(record):
    print(json.dumps(record), flush=True)


def bench_shapes(n):
    from qml_shell import run_qml

    times, values, spikes = load_series(n)
    dec_ms, (xs, ys) = time_decimate(times, values)
    sx = [times[i] for i in spikes]
    sy = [values[i] for i in spikes]
    png = os.path.join(OUT, f"shapes_{n}.png")
    start = time.perf_counter()
    try:
        render = run_qml(
            os.path.join(HERE, "chart_shapes.qml"), xs, ys, sx, sy, png, FRAMES
        )
    except Exception as exc:
        emit({"candidate": "shapes", "n": n, "error": f"{type(exc).__name__}: {exc}"})
        return
    update_ms = (time.perf_counter() - start) * 1000.0 - sum(render)
    emit(
        {
            "candidate": "shapes",
            "n": n,
            "decimate_ms": round(dec_ms, 3),
            "update_ms": round(update_ms / max(1, FRAMES), 3),
            "render_ms_p50": round(statistics.median(render), 3),
            "png": png,
            **verify_png(png),
        }
    )


def bench_canvas(n):
    from qml_shell import run_qml

    times, values, spikes = load_series(n)
    dec_ms, (xs, ys) = time_decimate(times, values)
    sx = [times[i] for i in spikes]
    sy = [values[i] for i in spikes]
    png = os.path.join(OUT, f"canvas_{n}.png")
    start = time.perf_counter()
    try:
        render = run_qml(
            os.path.join(HERE, "chart_canvas.qml"), xs, ys, sx, sy, png, FRAMES
        )
    except Exception as exc:
        emit({"candidate": "canvas", "n": n, "error": f"{type(exc).__name__}: {exc}"})
        return
    update_ms = (time.perf_counter() - start) * 1000.0 - sum(render)
    emit(
        {
            "candidate": "canvas",
            "n": n,
            "decimate_ms": round(dec_ms, 3),
            "update_ms": round(update_ms / max(1, FRAMES), 3),
            "render_ms_p50": round(statistics.median(render), 3),
            "png": png,
            **verify_png(png),
        }
    )


def bench_painted(n):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # The QML disk cache can poison plugin resolution after a killed run;
    # benchmarks must be deterministic, so always compile QML fresh.
    os.environ["QML_DISABLE_DISK_CACHE"] = "1"
    times, values, spikes = load_series(n)
    dec_ms, (xs, ys) = time_decimate(times, values)
    sx = [times[i] for i in spikes]
    sy = [values[i] for i in spikes]
    png = os.path.join(OUT, f"painted_{n}.png")
    try:
        from PySide6.QtGui import QImage
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtCore import QUrl
        from PySide6.QtWidgets import QApplication
        from painted_chart import PaintedChart
        from PySide6.QtQml import qmlRegisterType

        qmlRegisterType(PaintedChart, "PerfLensChart", 1, 0, "PaintedChart")
        app = QApplication.instance()
        assert app is not None
        engine = QQmlApplicationEngine()
        engine.load(os.path.join(HERE, "chart_painted.qml"))
        if not engine.rootObjects():
            raise RuntimeError("QML failed to load")
        root = engine.rootObjects()[0]
        from PySide6.QtQuick import QQuickWindow

        window = root if isinstance(root, QQuickWindow) else None
        if window is None:
            for child in root.findChildren(QQuickWindow):
                window = child
                break
        window.setGeometry(0, 0, 1100, 500)
        window.show()
        app.processEvents()
        start = time.perf_counter()
        chart = root.findChild(PaintedChart)
        chart.setData(xs, ys, sx, sy)
        app.processEvents()
        update_ms = (time.perf_counter() - start) * 1000.0
        render = []
        for _ in range(FRAMES):
            tick = time.perf_counter()
            image = window.grabWindow()
            image.save(png)
            render.append((time.perf_counter() - tick) * 1000.0)
    except Exception as exc:
        emit(
            {
                "candidate": "painted",
                "n": n,
                "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
            }
        )
        return
    emit(
        {
            "candidate": "painted",
            "n": n,
            "decimate_ms": round(dec_ms, 3),
            "update_ms": round(update_ms, 3),
            "render_ms_p50": round(statistics.median(render), 3),
            "png": png,
            **verify_png(png),
        }
    )


def bench_pyqtgraph(n):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # The QML disk cache can poison plugin resolution after a killed run;
    # benchmarks must be deterministic, so always compile QML fresh.
    os.environ["QML_DISABLE_DISK_CACHE"] = "1"
    times, values, spikes = load_series(n)
    dec_ms, (xs, ys) = time_decimate(times, values)
    sx = [times[i] for i in spikes]
    sy = [values[i] for i in spikes]
    png = os.path.join(OUT, f"pyqtgraph_{n}.png")
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        assert app is not None
        import pyqtgraph as pg

        widget = pg.PlotWidget(background=(13, 21, 26))
        widget.resize(1100, 500)
        widget.show()
        app.processEvents()
        start = time.perf_counter()
        widget.plot(xs, ys, pen=pg.mkPen((101, 214, 196), width=1.5))
        scatter = pg.ScatterPlotItem(
            x=sx, y=sy, symbol="o", size=6, brush=(255, 140, 140)
        )
        widget.addItem(scatter)
        app.processEvents()
        update_ms = (time.perf_counter() - start) * 1000.0
        render = []
        for _ in range(FRAMES):
            tick = time.perf_counter()
            image = widget.grab().toImage()
            image.save(png)
            render.append((time.perf_counter() - tick) * 1000.0)
    except Exception as exc:
        emit(
            {
                "candidate": "pyqtgraph",
                "n": n,
                "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
            }
        )
        return
    emit(
        {
            "candidate": "pyqtgraph",
            "n": n,
            "decimate_ms": round(dec_ms, 3),
            "update_ms": round(update_ms, 3),
            "render_ms_p50": round(statistics.median(render), 3),
            "png": png,
            **verify_png(png),
        }
    )


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    # One QApplication for the whole process: widgets and QML share it.
    # (Creating QGuiApplication here and QApplication later crashes.)
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    drivers = {
        "shapes": bench_shapes,
        "canvas": bench_canvas,
        "painted": bench_painted,
        "pyqtgraph": bench_pyqtgraph,
    }
    for n in SIZES:
        for name, driver in drivers.items():
            if which != "all" and which != name:
                continue
            try:
                driver(n)
            except Exception as exc:  # noqa: BLE001 - record, don't stop
                emit(
                    {
                        "candidate": name,
                        "n": n,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )


if __name__ == "__main__":
    main()
