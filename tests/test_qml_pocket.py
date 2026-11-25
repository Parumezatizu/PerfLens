"""Pocket preview shell: headless render, navigation, and theme isolation.

The pocket shell is an additional front end. These tests pin that it loads
with the same bridges as the existing QML shell, that its palette is not
affected by ``PERFLENS_QML_THEME``, and that main.qml still loads unchanged.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtGui import QGuiApplication

    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        env.setenv("QT_QUICK_BACKEND", "software")
        env.setenv("PERFLENS_REDUCED_MOTION", "1")
        # A non-pocket theme must not leak into the pocket shell.
        env.setenv("PERFLENS_QML_THEME", "dark")
        yield QGuiApplication.instance() or QGuiApplication([])


def _csv(tmp_path: Path) -> Path:
    rows = ["FrameTime,ProcessID"]
    rows += ["16.6,1"] * 300
    for _ in range(3):
        rows.append("400.0,1")
        rows += ["16.6,1"] * 100
    path = tmp_path / "計測 pocket.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _engine(*, pocket: bool = True):
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    engine = _create_engine(bridge, results, games, pocket=pocket)
    return engine, bridge, results, games


def _close(games, results, engine) -> None:
    games.wait_for_scan()
    results.wait_for_load()
    del engine


def _settle(results, app) -> None:
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtTest import QTest

    timer = QElapsedTimer()
    timer.start()
    while results.qobject.property("busy") and timer.elapsed() < 5000:
        app.processEvents()
        QTest.qWait(5)


def _visual_named(root, name: str):
    """Repeater delegates are visual children, not QObject children."""
    from PySide6.QtQuick import QQuickItem

    def walk(item):
        if not isinstance(item, QQuickItem):
            return None
        if item.objectName() == name:
            return item
        for child in item.childItems():
            found = walk(child)
            if found is not None:
                return found
        return None

    return walk(root.contentItem())


def test_pocket_shell_navigates(qt_app) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    engine, bridge, results, games = _engine()
    try:
        roots = engine.rootObjects()
        assert roots, "pocket shell failed to load"
        root = roots[0]
        assert root.objectName() == "pocketWindow"

        pages = root.findChild(QObject, "pocketPages")
        assert pages is not None
        assert pages.property("currentIndex") == 0
        for key in ("home", "results", "history", "help"):
            assert _visual_named(root, "pocketTab" + key) is not None

        help_tab = _visual_named(root, "pocketTabhelp")
        point = help_tab.mapToScene(QPointF(help_tab.width() / 2, help_tab.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        qt_app.processEvents()
        assert bridge.qobject.property("screen") == "help"
        assert pages.property("currentIndex") == 3

        bridge.qobject.show("results")
        qt_app.processEvents()
        assert pages.property("currentIndex") == 1
    finally:
        _close(games, results, engine)


def test_pocket_renders_csv_with_trace_colors(qt_app, tmp_path: Path) -> None:
    from PySide6.QtCore import QObject, QPointF, QUrl
    from PySide6.QtTest import QTest

    engine, bridge, results, games = _engine()
    try:
        root = engine.rootObjects()[0]
        bridge.qobject.show("results")
        results.qobject.open_csv(QUrl.fromLocalFile(str(_csv(tmp_path))))
        _settle(results, qt_app)
        assert results.qobject.property("ready") is True, results.qobject.property("note")
        assert results.qobject.property("spikes_x"), "spike candidates were not detected"
        # The painted chart updates on the next frame; grab after it paints.
        for _ in range(20):
            qt_app.processEvents()
            QTest.qWait(5)

        chart = root.findChild(QObject, "pocketFrameTimeChart")
        assert chart is not None and chart.isVisible()
        image = root.grabWindow()
        assert not image.isNull()
        x0, y0 = chart.mapToScene(QPointF()).toTuple()
        width, height = int(chart.width()), int(chart.height())
        colors = {
            image.pixel(x, y) & 0xffffff
            for y in range(int(y0), int(y0) + height)
            for x in range(int(x0), int(x0) + width)
        }
        # Pocket tokens: system-blue trace and coral stutter markers.
        assert 0x2F6BFF in colors
        assert 0xFF4D4F in colors
    finally:
        _close(games, results, engine)


def test_pocket_uses_light_palette_despite_theme_env(qt_app) -> None:
    from PySide6.QtGui import QGuiApplication, QPalette

    engine, bridge, results, games = _engine()
    try:
        assert engine.rootObjects()
        window = QGuiApplication.palette().color(QPalette.ColorRole.Window)
        assert window.name() == "#f2f4f9"
    finally:
        _close(games, results, engine)


def test_pocket_csv_button_opens_dialog(qt_app) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        pytest.skip("QML FileDialog stays hidden under the Windows offscreen plugin")

    engine, bridge, results, games = _engine()
    try:
        root = engine.rootObjects()[0]
        button = root.findChild(QObject, "pocketOpenCsv")
        assert button is not None
        # The CSV hero now sits below the capture card and candidates.
        scroll = root.findChild(QObject, "homeScroll")
        assert scroll is not None
        scroll.setProperty("contentY", scroll.property("contentHeight"))
        for _ in range(10):
            qt_app.processEvents()
            QTest.qWait(5)
        point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        dialog = root.findChild(QObject, "pocketCsvDialog")
        assert dialog is not None
        for _ in range(40):
            qt_app.processEvents()
            QTest.qWait(5)
            if dialog.property("visible"):
                break
        assert dialog.property("visible") is True
        dialog.setProperty("visible", False)
    finally:
        _close(games, results, engine)


def test_default_qml_shell_still_loads(qt_app) -> None:
    from PySide6.QtCore import QObject

    engine, bridge, results, games = _engine(pocket=False)
    try:
        root = engine.rootObjects()[0]
        assert root.findChild(QObject, "gameList") is not None
        assert root.findChild(QObject, "csvDialog") is not None
    finally:
        _close(games, results, engine)


def test_cli_defaults_to_pocket() -> None:
    from perflens.cli import build_parser

    args = build_parser().parse_args(["gui", "--toolkit", "pocket"])
    assert args.toolkit == "pocket"
    default = build_parser().parse_args(["gui"])
    assert default.toolkit == "pocket"
    explicit_tk = build_parser().parse_args(["gui", "--toolkit", "tk"])
    assert explicit_tk.toolkit == "tk"


def test_effective_toolkit_falls_back_without_qt(monkeypatch) -> None:
    from perflens import cli

    monkeypatch.setattr(cli, "_qt_available", lambda: False)
    assert cli._effective_toolkit("pocket") == "tk"
    assert cli._effective_toolkit("qml") == "qml"

    monkeypatch.setattr(cli, "_qt_available", lambda: True)
    assert cli._effective_toolkit("pocket") == "pocket"
    assert cli._effective_toolkit("tk") == "tk"


def test_window_icon_uses_oscilloscope_mark(qt_app) -> None:
    from perflens.qml_app import _window_icon

    icon = _window_icon()
    assert not icon.isNull()
    assert icon.pixmap(16).size().width() == 16
    image = icon.pixmap(256).toImage()
    assert not image.isNull()
    colors = {
        image.pixel(x, y) & 0xffffff
        for y in range(0, 256, 2)
        for x in range(0, 256, 2)
    }
    # Trace and spike dot colours from the adopted proposal.
    assert 0x75FADC in colors
    assert 0xFF90AB in colors


def test_results_bridge_saves_csv_as_run(qt_app, tmp_path: Path) -> None:
    from perflens.artifact_store import FilesystemArtifactStore
    from perflens.qml_bridge import ResultsBridge

    results = ResultsBridge(platform_root=tmp_path)
    assert results.load_csv(str(_csv(tmp_path))) is True
    assert results.qobject.property("canSaveRun") is True

    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtTest import QTest

    results.save_run()
    timer = QElapsedTimer()
    timer.start()
    while not results.qobject.property("savedRun") and timer.elapsed() < 5000:
        qt_app.processEvents()
        QTest.qWait(5)
    assert results.qobject.property("savedRun") is True
    assert results.qobject.property("canSaveRun") is False
    assert FilesystemArtifactStore(tmp_path).count_run_directories() == 1


def test_results_bridge_surfaces_session_notes(qt_app) -> None:
    from types import SimpleNamespace

    from perflens.analysis import AnalysisPipeline
    from perflens.diagnostics import BottleneckAnalyzer
    from perflens.presentation import build_demo_capture
    from perflens.qml_bridge import ResultsBridge

    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    result = SimpleNamespace(
        capture=capture,
        analysis=analysis,
        diagnostic=diagnostic,
        warnings=("計測開始直前にフォーカスを確認できませんでした。",),
        etl_analysis=SimpleNamespace(
            status="unavailable", reason_code="extractor_unavailable", candidates=(),
        ),
        etw_correlation=None,
        platform_manifest=None,
        paths=SimpleNamespace(session_id="s1", capture_path=Path("demo.csv")),
    )
    results = ResultsBridge()
    results.load_session(result)
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtTest import QTest

    timer = QElapsedTimer()
    timer.start()
    while results.qobject.property("busy") and timer.elapsed() < 5000:
        qt_app.processEvents()
        QTest.qWait(5)
    note = results.qobject.property("sessionNote")
    assert "ETL詳細解析" in note
    assert "抽出器" in note
    assert "注意" in note
