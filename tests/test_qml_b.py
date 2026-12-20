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
        assert colors["accent"] == "#DC2626"
        assert colors["bg"] == "#0B0C0E"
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


def _text_rects(root, needles):
    """Map needle -> (scene rect, full text) for visible Text items."""

    from PySide6.QtCore import QRectF
    from PySide6.QtQuick import QQuickItem

    found: dict[str, tuple[QRectF, str]] = {}

    def walk(item: QQuickItem) -> None:
        for child in item.childItems():
            if child.metaObject().className().startswith("QQuickText"):
                text = str(child.property("text") or "")
                for needle in needles:
                    if needle in text and needle not in found:
                        found[needle] = (
                            child.mapRectToScene(
                                QRectF(0, 0, child.width(), child.height())
                            ),
                            text,
                        )
            walk(child)

    walk(root.contentItem())
    return found


def test_b_results_layout_does_not_wait_for_another_frame(qt_app, tmp_path) -> None:
    """The KPI cells and the analysis lists must be positioned on their own.

    The results page can be built while the window is hidden (a capture stop
    still opens it), and a Grid/Column only lays out the children of its last
    pass. That used to leave the four metrics stacked at x == 0 and the
    evidence/limitation lists at y == 0, painting over the title.
    """

    from pathlib import Path
    from types import SimpleNamespace

    from PySide6.QtTest import QTest

    from perflens.analysis import AnalysisPipeline
    from perflens.diagnostics import BottleneckDiagnostic, DiagnosticEvidence
    from perflens.presentation import build_demo_capture

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.setProperty("screen", "results")
        QTest.qWait(50)

        capture = build_demo_capture()
        analysis = AnalysisPipeline().run(capture)
        diagnostic = BottleneckDiagnostic(
            kind="MIXED",
            confidence="MEDIUM",
            title="CPUとGPUの両方が高負荷の可能性",
            summary="中程度の確信度で、CPUとGPUの両方に強い負荷が見られ、単一の原因に絞れません。",
            evidence=(
                DiagnosticEvidence(
                    "BUSY_TIME_PRIMARY", "CPU/GPUのbusy時間を主な根拠にしています。"
                ),
            ),
            limitations=(
                "計測方法がRTSSのため、CPU/GPUの負荷（Busy時間・使用率）は取得できません。",
                "PresentMonのms値はフレーム内のbusy時間であり、CPU/GPU全体の使用率ではありません。",
            ),
        )
        results.load_session(
            SimpleNamespace(
                capture=capture,
                analysis=analysis,
                diagnostic=diagnostic,
                warnings=(),
                platform_manifest=None,
                paths=SimpleNamespace(session_id="layout", capture_path=Path("demo.csv")),
            )
        )
        for _ in range(80):
            QTest.qWait(25)
            if results.qobject.property("ready"):
                break
        assert results.qobject.property("ready") is True

        labels = ("平均FPS", "1% Low", "95%フレーム時間", "スタッター候補")
        rects = _text_rects(root, labels)
        assert len(rects) == 4
        # Narrow report: 2x2, so two distinct columns and two rows.
        assert len({round(rect.left()) for rect, _ in rects.values()}) == 2
        assert len({round(rect.top()) for rect, _ in rects.values()}) == 2

        root.setWidth(1400)
        QTest.qWait(80)
        rects = _text_rects(root, labels)
        assert len({round(rect.left()) for rect, _ in rects.values()}) == 4

        blocks = _text_rects(root, ("根拠", "計測方法がRTSS", "注意点", "次に試すこと"))
        evidence = blocks["根拠"][0]
        limitations = blocks["計測方法がRTSS"][0]
        caveats = blocks["注意点"][0]
        assert caveats.top() > evidence.top()
        assert limitations.top() > caveats.top()
        # Both limitations share one Text instead of one unpositioned item each.
        assert blocks["計測方法がRTSS"][1].count("\n") == 1
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()


def test_b_results_labels_a_capture_by_game_and_time(qt_app, tmp_path) -> None:
    """The inspector names the capture after the game, not the file stem."""

    engine, results, games, settings = _engine(tmp_path)
    try:
        csv_path = tmp_path / "pmcap-r5apex_dx12.exe-260822-214519.csv"
        csv_path.write_text(
            "Application,ProcessID,TimeInSeconds,MsBetweenPresents\n"
            "r5apex_dx12.exe,4242,0.00000,16.700\n"
            "r5apex_dx12.exe,4242,0.01670,16.700\n",
            encoding="utf-8",
        )
        assert results.load_csv(str(csv_path)) is True
        assert results.qobject.property("source") == "r5apex_dx12.exe · 2026-08-22 21:45"
        assert results.qobject.property("sessionFile") == csv_path.name
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()

def test_b_history_screen_lists_compares_and_opens(qt_app, tmp_path) -> None:
    from datetime import datetime, timezone

    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    from perflens.comparison import MetricComparison
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge
    from perflens.qml_history import HistoryBridge
    from perflens.qml_settings import SettingsBridge
    from perflens.visualization import ComparisonView, SessionBrowserItem

    def item(run_id: str, name: str) -> SessionBrowserItem:
        return SessionBrowserItem(
            run_id=run_id,
            state="complete",
            application_name=name,
            application_version=None,
            started_at=datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc),
            ended_at=None,
            machine_id=None,
            environment_id=None,
            artifact_count=2,
            has_raw_capture=True,
            has_analysis=True,
        )

    def comparison_view() -> ComparisonView:
        metric = MetricComparison(
            key="average_fps",
            unit="FPS",
            scope="run",
            definition_version="1",
            baseline_value=80.0,
            target_value=90.0,
            delta=10.0,
            relative_delta=0.125,
            baseline_evidence_artifact_ids=("a1",),
            target_evidence_artifact_ids=("a2",),
        )
        return ComparisonView("r1", "r2", True, (metric,), ())

    opened: list[str] = []
    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    settings = SettingsBridge(tmp_path / "settings.json")
    history = HistoryBridge(
        results=results,
        browser_loader=lambda: ((item("r1", "Game A"), item("r2", "Game B")), 0),
        opener=lambda run_id: opened.append(run_id),
        comparator=lambda ids: comparison_view(),
    )
    engine = _create_engine(
        bridge,
        results,
        games,
        pocket=True,
        shell="PerfLens.qml",
        settings=settings,
        history=history,
    )
    try:
        root = engine.rootObjects()[0]
        root.setProperty("screen", "history")
        QTest.qWait(80)
        for _ in range(150):
            if history.qobject.property("count") == 2:
                break
            QTest.qWait(20)
        assert root.findChild(QObject, "bHistoryPage") is not None
        assert root.findChild(QObject, "bHistoryList") is not None
        assert history.qobject.property("count") == 2
        assert "Game A" in _text_rects(root, ("Game A",))

        compare = root.findChild(QObject, "bHistoryCompareButton")
        assert compare is not None
        assert compare.property("enabled") is False
        history.qobject.toggle(0)
        history.qobject.toggle(1)
        QTest.qWait(30)
        assert compare.property("enabled") is True

        point = compare.mapToScene(QPointF(compare.width() / 2, compare.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        for _ in range(150):
            if history.qobject.property("comparisonVisible"):
                break
            QTest.qWait(20)
        assert history.qobject.property("comparisonVisible") is True
        panel = root.findChild(QObject, "bHistoryComparePanel")
        assert panel is not None
        assert panel.property("visible") is True
        assert "平均FPS" in _text_rects(root, ("平均FPS",))

        close = root.findChild(QObject, "bHistoryCloseButton")
        assert close is not None
        close_point = close.mapToScene(QPointF(close.width() / 2, close.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=close_point)
        QTest.qWait(40)
        assert history.qobject.property("comparisonVisible") is False

        history.qobject.open(0)
        for _ in range(150):
            if root.property("screen") == "results" and opened == ["r1"]:
                break
            QTest.qWait(20)
        assert opened == ["r1"]
        assert root.property("screen") == "results"
    finally:
        del engine
    history.wait_for_work()
    results.wait_for_load()
    games.wait_for_scan()

def _find_quick_item(root, name):
    from PySide6.QtQuick import QQuickItem

    found = None

    def walk(item) -> None:
        nonlocal found
        if found is not None:
            return
        if isinstance(item, QQuickItem) and item.objectName() == name:
            found = item
            return
        for child in item.childItems():
            walk(child)

    walk(root.contentItem())
    return found


def test_results_nav_is_visibly_disabled_until_a_result_exists(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        nav = _find_quick_item(root, "bNavItem_results")
        assert nav is not None
        assert float(nav.property("opacity")) < 0.6
        assert "計測結果がまだありません" in settings.qobject.property("strings")["nav.resultsDisabled"]

        point = nav.mapToScene(QPointF(nav.width() / 2, nav.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(20)
        assert root.property("screen") == "select"

        rows = ["FrameTime,ProcessID"] + ["16.6,1"] * 10
        csv_path = tmp_path / "nav-result.csv"
        csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        assert results.load_csv(str(csv_path)) is True
        assert results.qobject.property("ready") is True
        QTest.qWait(60)
        nav = _find_quick_item(root, "bNavItem_results")
        assert nav is not None
        assert float(nav.property("opacity")) == 1.0

        point = nav.mapToScene(QPointF(nav.width() / 2, nav.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(40)
        assert root.property("screen") == "results"
    finally:
        del engine
    results.wait_for_load()
    games.wait_for_scan()
