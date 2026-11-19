"""Headless bridge tests and a Qt Quick software-rendering smoke test."""

from __future__ import annotations

from pathlib import Path

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    from PySide6.QtGui import QGuiApplication

    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        env.setenv("QT_QUICK_BACKEND", "software")
        env.setenv("PERFLENS_QML_THEME", "vivid")
        # Deterministic pixels: screen/entry fades break mid-fade grabs.
        env.setenv("PERFLENS_REDUCED_MOTION", "1")
        yield QGuiApplication.instance() or QGuiApplication([])


def _csv(tmp_path: Path, spikes: int = 3) -> Path:
    rows = ["FrameTime,ProcessID"]
    rows += ["16.6,1"] * 300
    for _ in range(spikes):
        rows.append("400.0,1")
        rows += ["16.6,1"] * 100
    path = tmp_path / "計測 #1.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_bridge_loads_csv_and_reports_spikes(tmp_path: Path) -> None:
    from perflens.presentation import analyze_capture_file_with_data
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    path = _csv(tmp_path)
    assert bridge.load_csv(str(path)) is True
    presentation, _, analysis = analyze_capture_file_with_data(path)
    assert bridge.qobject.property("title") == presentation.title
    assert bridge.qobject.property("subtitle") == presentation.summary
    assert bridge.qobject.property("source") == path.name
    assert bridge.qobject.property("average_fps") not in ("", "—")
    xs = bridge.qobject.property("xs")
    ys = bridge.qobject.property("ys")
    assert len(xs) == len(ys) > 0
    assert max(ys) == 400.0
    assert bridge.qobject.property("spikes_x") == [item.time_seconds for item in analysis.stutter_candidates]


def test_bridge_rejects_missing_csv(tmp_path: Path) -> None:
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    assert bridge.load_csv(str(tmp_path / "nope.csv")) is False
    assert bridge.qobject.property("ready") is False
    assert "読み込めませんでした" in bridge.qobject.property("note")
    assert bridge.load_csv(str(_csv(tmp_path))) is True
    old_points = bridge.qobject.property("xs")
    assert bridge.qobject.property("note") == ""
    assert bridge.load_csv(str(tmp_path / "nope.csv")) is False
    assert bridge.qobject.property("xs") == old_points


def test_bridge_window_selection_uses_lod(tmp_path: Path) -> None:
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    assert bridge.load_csv(str(_csv(tmp_path))) is True
    obj = bridge.qobject
    overview = obj.property("xs")
    obj.set_window(1.0, 2.0)
    assert 0 < len(obj.property("xs")) < len(overview)
    assert all(0.0 <= x <= 2.0 for x in obj.property("xs"))
    assert obj.property("spikes_x") == []
    obj.pan_by(2.0)
    assert 4.0 <= obj.property("window_start") < obj.property("window_end") <= 6.0
    assert obj.property("spikes_x")
    obj.set_window(float("nan"), 2.0)
    assert obj.property("window_start") == pytest.approx(4.0)
    obj.reset_window()
    assert obj.property("xs") == overview


def test_qml_opens_renders_and_navigates_csv(tmp_path: Path, qt_app) -> None:
    from PySide6.QtCore import QElapsedTimer, QMetaObject, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QSignalSpy, QTest

    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    engine = _create_engine(bridge, results)
    try:
        assert engine.rootObjects()
        root = engine.rootObjects()[0]
        dialog = root.findChild(QtCore.QObject, "csvDialog")
        assert dialog.setProperty("selectedFile", QUrl.fromLocalFile(str(_csv(tmp_path))))
        assert QMetaObject.invokeMethod(dialog, "accepted")
        assert bridge.qobject.property("screen") == "results"
        obj = results.qobject
        assert obj.property("busy") is True
        timer = QElapsedTimer()
        timer.start()
        while obj.property("busy") and timer.elapsed() < 5000:
            qt_app.processEvents()
            QTest.qWait(5)
        assert obj.property("busy") is False
        assert obj.property("ready") is True, obj.property("note")

        chart = root.findChild(QtCore.QObject, "frameTimeChart")
        assert chart.isVisible()
        x0, y0 = chart.mapToScene(QPointF()).toTuple()
        width, height = int(chart.width()), int(chart.height())
        # The software-rendered crop must contain both the trace and a marker.
        # Theme-pinned: vivid trace/spike (PERFLENS_QML_THEME=vivid in qt_app).
        image = root.grabWindow()
        assert not image.isNull()
        colors = {
            image.pixel(x, y) & 0xffffff
            for y in range(int(y0), int(y0) + height)
            for x in range(int(x0), int(x0) + width)
        }
        assert 0x75fadc in colors
        assert 0xff90ab in colors

        midpoint = QPoint(round(x0 + width / 2), round(y0 + height / 2))
        overview_end = obj.property("window_end")
        event = QWheelEvent(
            QPointF(midpoint), QPointF(root.mapToGlobal(midpoint)),
            QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        )
        qt_app.sendEvent(root, event)
        start, end = obj.property("window_start"), obj.property("window_end")
        assert end - start == pytest.approx(overview_end * 0.8)
        chart_changes = QSignalSpy(obj.chartChanged)
        QTest.mousePress(root, Qt.MouseButton.LeftButton, pos=midpoint)
        drag_end = midpoint - QPoint(width // 20, 0)
        QTest.mouseMove(root, midpoint - QPoint(width // 40, 0))
        QTest.mouseMove(root, drag_end)
        QTest.mouseRelease(root, Qt.MouseButton.LeftButton, pos=drag_end)
        assert obj.property("window_start") > start
        assert obj.property("window_end") - obj.property("window_start") == pytest.approx(end - start)
        assert chart_changes.count() == 1
    finally:
        results.wait_for_load()
        del engine
