"""Headless bridge tests and a Qt Quick software-rendering smoke test."""

from __future__ import annotations

import time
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


def test_bridge_loads_csv_async_with_environment_and_limitation(qt_app, tmp_path: Path) -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtTest import QTest

    from perflens.qml_bridge import ResultsBridge

    results = ResultsBridge()
    loader_calls = []

    def environment_loader():
        loader_calls.append(True)
        return SimpleNamespace(
            findings=(SimpleNamespace(to_payload=lambda: {"title": "環境", "detail": "d"}),)
        )

    finished = []
    started = results.load_csv_async(
        str(_csv(tmp_path)),
        environment_loader=environment_loader,
        method_limitation="計測方法がRTSSのための限定テスト",
        note="方式メモ",
        on_finished=lambda ok, err: finished.append((ok, err)),
    )
    assert started is True
    assert results.qobject.property("busy") is True
    timer = QElapsedTimer()
    timer.start()
    while results.qobject.property("busy") is not False and timer.elapsed() < 5000:
        qt_app.processEvents()
        QTest.qWait(5)
    results.wait_for_load()
    assert loader_calls == [True]
    assert finished == [(True, "")]
    assert results.qobject.property("ready") is True
    assert results.qobject.property("environmentChecked") is True
    assert results.qobject.property("environmentFindings")
    assert "計測方法がRTSSのための限定テスト" in results.qobject.property("limitations")
    assert "方式メモ" in results.qobject.property("note")


def test_bridge_load_csv_async_rejects_when_busy(qt_app, tmp_path: Path) -> None:
    from perflens.qml_bridge import ResultsBridge

    results = ResultsBridge()
    assert results.load_csv_async(str(_csv(tmp_path)), note="1本目") is True
    assert results.load_csv_async(str(_csv(tmp_path))) is False
    timer_start = time.monotonic()
    while results.qobject.property("busy") is not False and (
        time.monotonic() - timer_start
    ) < 5:
        qt_app.processEvents()
    results.wait_for_load()
    assert results.qobject.property("note") == "1本目"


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
    from perflens.qml_games import GamesBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    engine = _create_engine(bridge, results, games)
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
        # Let the chart repaint before grabbing: the paint is a queued update.
        for _ in range(20):
            qt_app.processEvents()
            QTest.qWait(5)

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
        games.wait_for_scan()
        results.wait_for_load()
        del engine


def test_qml_games_scan_and_select(qt_app, monkeypatch) -> None:
    import os
    from threading import Event, get_ident

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    from perflens import qml_games
    from perflens.processes import ProcessCandidate, ProcessIdentity
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge

    caller = get_ident()
    release = Event()
    windowed = ProcessIdentity(12, "windowed.exe", r"C:\Games\Windowed Game\bin\windowed.exe")
    borderless = ProcessIdentity(42, "borderless.exe")
    low = ProcessIdentity(7, "hidden.exe")
    scans = []

    class StubProvider:
        def list_candidates(self, include_low_confidence=False):
            scans.append((get_ident(), include_low_confidence))
            if len(scans) == 1:
                if not release.wait(5):
                    raise TimeoutError("test scan was not released")
                return (
                    ProcessCandidate(windowed, "Windowed", True, True, 110, ("foreground window",)),
                    ProcessCandidate(borderless, "<b>Borderless</b>", True, False, 60, ("visible window",)),
                    ProcessCandidate(low, None, False, False, 10, ()),
                    ProcessCandidate(ProcessIdentity(9, "system.exe"), None, False, False, 10,
                                     ("system process",)),
                    ProcessCandidate(ProcessIdentity(99, "negative.exe"), None, False, False, -1, ()),
                    ProcessCandidate(ProcessIdentity(os.getpid(), "pythonw.exe"), "PerfLens", True, True, 150,
                                     ("foreground window",)),
                )
            if len(scans) == 2:
                raise OSError("test discovery failure")
            return ()

    def filling(pids):
        assert pids == {12, 42}
        return {42}

    monkeypatch.setattr(qml_games, "WindowsProcessProvider", StubProvider)
    monkeypatch.setattr(qml_games, "_monitor_filling_pids", filling)
    games = qml_games.GamesBridge(read=qml_games._read_windows_games)
    obj = games.qobject
    bridge, results = PerfLensBridge(), ResultsBridge()
    engine = _create_engine(bridge, results, games)
    try:
        assert engine.rootObjects()
        root = engine.rootObjects()[0]
        status = root.findChild(QtCore.QObject, "gamesStatus")
        refresh = root.findChild(QtCore.QObject, "refreshGamesButton")
        start = root.findChild(QtCore.QObject, "startCaptureButton")
        selection = root.findChild(QtCore.QObject, "selectedGameLabel")

        def click(item):
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
            QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)

        assert "検索中" in status.property("text")
        assert not refresh.property("enabled")
        assert not start.property("enabled")
        obj.refresh()  # A second scan cannot start while the first is blocked.
        release.set()
        assert games.wait_for_scan()
        qt_app.processEvents()
        assert scans[0][0] != caller
        assert [include_low for _, include_low in scans] == [False]
        assert status.property("text") == "2件の候補"
        assert refresh.property("enabled")

        labels = ["<b>Borderless</b>", "Windowed Game"]
        assert [obj.data(obj.index(row, 0)) for row in range(2)] == labels
        role = Qt.ItemDataRole.UserRole + 1
        roles = obj.roleNames()
        assert roles[role] == b"gameLabel"
        assert {bytes(value) for value in roles.values()} >= {b"gameLabel", b"exeName", b"processId", b"executablePath"}
        assert [obj.data(obj.index(row, 0), role) for row in range(2)] == labels
        view = root.findChild(QtCore.QObject, "gameList")
        assert QtCore.QMetaObject.invokeMethod(view, "forceLayout")
        # ListView delegates are visual children of its content item.
        content = view.property("contentItem")
        rows = {child.objectName(): child for child in content.childItems()}
        for index, label in enumerate(labels):
            text = rows[f"gameRow{index}"].property("contentItem")
            assert text.property("text") == label
        click(rows["gameRow1"])
        assert games.selected_identity == windowed
        assert selection.property("text") == "選択中: Windowed Game"
        QTest.keyClick(root, Qt.Key.Key_Up)
        assert games.selected_identity == borderless
        assert not start.property("enabled")

        click(refresh)
        assert "検索中" in status.property("text")
        assert games.selected_identity is None
        assert obj.rowCount() == 0
        assert games.wait_for_scan()
        qt_app.processEvents()
        assert "取得失敗" in status.property("text")
        assert refresh.property("enabled")
        click(refresh)
        assert games.wait_for_scan()
        qt_app.processEvents()
        assert "0件" in status.property("text")
        assert obj.rowCount() == 0
        assert not start.property("enabled")
    finally:
        release.set()
        games.wait_for_scan()
        del engine


def test_non_windows_skips_game_enumeration(qt_app, monkeypatch) -> None:
    from perflens import qml_games

    monkeypatch.setattr(qml_games.sys, "platform", "linux")
    games = qml_games.GamesBridge()
    obj = games.qobject
    assert not obj.can_refresh
    obj.refresh()
    assert "Windows のみ" in obj.status
    assert obj.rowCount() == 0
