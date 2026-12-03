"""B shell (PerfLens.qml): load, language and palette reactivity."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtGui import QGuiApplication

    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        env.setenv("QT_QUICK_BACKEND", "software")
        env.setenv("PERFLENS_REDUCED_MOTION", "1")
        yield QGuiApplication.instance() or QGuiApplication([])


def _engine(tmp_path):
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge
    from perflens.qml_settings import SettingsBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    settings = SettingsBridge(tmp_path / "settings.json")
    engine = _create_engine(
        bridge,
        results,
        games,
        pocket=True,
        shell="PerfLens.qml",
        settings=settings,
    )
    return engine, results, games, settings


def test_b_shell_loads_and_exposes_theme(qt_app, tmp_path) -> None:
    engine, results, games, settings = _engine(tmp_path)
    try:
        roots = engine.rootObjects()
        assert len(roots) == 1
        root = roots[0]
        assert root.property("screen") == "select"
        assert root.property("title") == "PerfLens"
        colors = root.property("c")
        strings = root.property("t")
        assert colors["accent"] == "#C2410C"
        assert colors["bg"] == "#0E1626"
        assert strings["settings.title"] == "設定"
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()


def test_b_shell_follows_language_and_palette(qt_app, tmp_path) -> None:
    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        settings.qobject.setLanguage("en")
        from PySide6.QtTest import QTest

        QTest.qWait(20)
        assert root.property("t")["settings.title"] == "Settings"
        settings.qobject.setAccent("purple")
        settings.qobject.setBackground("paper")
        QTest.qWait(20)
        colors = root.property("c")
        assert colors["accent"] == "#7C3AED"
        assert colors["bg"] == "#F6F7F9"
        assert root.property("c")["dark"] == "0"
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()


def test_pocket_default_now_loads_the_b_shell(qt_app, tmp_path) -> None:
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    engine = _create_engine(bridge, results, games, pocket=True, settings=None)
    try:
        roots = engine.rootObjects()
        assert len(roots) == 1
        assert roots[0].objectName() == "perfLensWindow"
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()


def test_results_bridge_copies_the_ai_prompt(qt_app, tmp_path) -> None:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest

    from perflens.qml_bridge import ResultsBridge

    results = ResultsBridge()
    results.qobject.open_sample()
    for _ in range(25):
        QTest.qWait(40)
        if results.qobject.property("ready"):
            break
    assert results.qobject.property("ready") is True
    assert results.qobject.property("canCopyAiPrompt") is True
    assert results.qobject.copyAiPrompt() is True
    text = QGuiApplication.clipboard().text()
    assert text.startswith("# PerfLens 詳細分析依頼")
    results.wait_for_load()


def test_start_hotkey_capture_from_the_settings_page(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.setProperty("screen", "settings")
        QTest.qWait(50)
        settingsPage = root.findChild(QObject, "bSettingsPage")
        assert settingsPage is not None
        settingsPage.setProperty("section", "hotkey")
        QTest.qWait(50)
        scroll = root.findChild(QObject, "bSettingsScroll")
        assert scroll is not None
        button = root.findChild(QObject, "bChangeHotkey")
        assert button is not None
        content = scroll.property("contentItem")
        target = button.mapToItem(content, QPointF(button.width() / 2, button.height() / 2))
        scroll.setProperty("contentY", max(0, target.y() - 300))
        QTest.qWait(50)
        point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(20)
        QTest.keyPress(root, Qt.Key_F10, Qt.ControlModifier | Qt.ShiftModifier)
        QTest.keyRelease(root, Qt.Key_F10, Qt.ControlModifier | Qt.ShiftModifier)
        QTest.qWait(30)
        assert settings.qobject.property("startHotkey") == "ctrl+shift+f10"
        assert settings.qobject.property("startHotkeyLabel") == "Ctrl + Shift + F10"

        # Escape cancels the next capture without changing the shortcut.
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(20)
        QTest.keyPress(root, Qt.Key_Escape)
        QTest.keyRelease(root, Qt.Key_Escape)
        QTest.qWait(20)
        assert settings.qobject.property("startHotkey") == "ctrl+shift+f10"
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()


def test_session_environment_findings_are_exposed(qt_app, tmp_path) -> None:
    from types import SimpleNamespace

    from PySide6.QtTest import QTest

    from perflens.analysis import AnalysisPipeline
    from perflens.diagnostics import BottleneckAnalyzer
    from perflens.environment import (
        EnvironmentFinding,
        EnvironmentReport,
        EnvironmentSnapshot,
    )
    from perflens.presentation import build_demo_capture
    from perflens.qml_bridge import ResultsBridge

    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    report = EnvironmentReport(
        (
            EnvironmentFinding(
                "ON_BATTERY", "error", "バッテリー駆動", "AC電源に接続されていません。",
                "電源に接続して再計測してください。", {"battery_percent": 40},
            ),
        ),
        "test",
        "2026-11-26T00:00:00Z",
        EnvironmentSnapshot(platform="test"),
    )
    result = SimpleNamespace(
        paths=SimpleNamespace(session_id="env-test", capture_path=tmp_path / "capture.csv"),
        capture=capture,
        analysis=analysis,
        diagnostic=diagnostic,
        warnings=(),
        environment=report,
        platform_manifest=None,
        etl_analysis=None,
        etw_correlation=None,
        frame_time_view=None,
    )
    bridge = ResultsBridge()
    bridge.load_session(result)
    for _ in range(40):
        QTest.qWait(40)
        if bridge.qobject.property("ready"):
            break
    assert bridge.qobject.property("ready") is True
    assert bridge.qobject.property("environmentChecked") is True
    findings = bridge.qobject.property("environmentFindings")
    assert len(findings) == 1
    assert findings[0]["code"] == "ON_BATTERY"
    assert findings[0]["severity"] == "error"
    bridge.wait_for_load()


def test_b_results_shows_rotating_spinner_while_loading(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject
    from PySide6.QtTest import QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.setProperty("screen", "results")
        QTest.qWait(50)

        overlay = root.findChild(QObject, "resultsLoadingOverlay")
        spinner = root.findChild(QObject, "resultsLoadingSpinner")
        assert overlay is not None
        assert spinner is not None
        assert overlay.property("visible") is False

        rows = ["FrameTime,ProcessID"]
        rows += ["16.6,1"] * 300
        csv_path = tmp_path / "spinner.csv"
        csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        assert results.load_csv_async(str(csv_path), note="spin") is True
        assert results.qobject.property("busy") is True

        for _ in range(25):
            QTest.qWait(40)
            if overlay.property("visible") is True:
                break
        assert overlay.property("visible") is True

        # PERFLENS_REDUCED_MOTION=1 keeps the arc static until enabled.
        root.setProperty("animationsEnabled", True)
        QTest.qWait(80)
        assert float(spinner.property("rotation")) != 0.0

        for _ in range(50):
            QTest.qWait(40)
            if results.qobject.property("busy") is False:
                break
        assert results.qobject.property("busy") is False
        assert overlay.property("visible") is False
        assert results.qobject.property("ready") is True
        assert "spin" in results.qobject.property("note")
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()
