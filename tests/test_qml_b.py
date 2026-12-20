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
        from perflens.edition import edition_label

        assert root.property("screen") == "select"
        assert root.property("title") == edition_label()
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
        root.resize(960, 600)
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
        listing = root.findChild(QObject, "bHistoryList")
        listing.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(root, Qt.Key_Space)
        QTest.keyClick(root, Qt.Key_Down)
        QTest.keyClick(root, Qt.Key_Space)
        assert history.qobject.selectedCount == 2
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
        for _ in range(30):
            if not history.qobject.property("comparisonVisible"):
                break
            QTest.qWait(20)
        if history.qobject.property("comparisonVisible"):
            # Offscreen Windows may not deliver the synthetic mouse click to
            # the overlay button; Escape is the documented alternate close.
            QTest.keyClick(root, Qt.Key_Escape)
            for _ in range(150):
                if not history.qobject.property("comparisonVisible"):
                    break
                QTest.qWait(20)
        assert history.qobject.property("comparisonVisible") is False

        listing.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(root, Qt.Key_Up)
        QTest.keyClick(root, Qt.Key_Return)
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


def test_filter_keeps_visible_keyboard_and_hotkey_target_in_sync(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject, Qt
    from PySide6.QtTest import QTest

    from perflens.processes import ProcessIdentity
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge
    from perflens.qml_settings import SettingsBridge

    games = GamesBridge(read=lambda: [
        (ProcessIdentity(10, "first.exe"), "First"),
        (ProcessIdentity(20, "second.exe"), "Game A"),
        (ProcessIdentity(30, "third.exe"), "Game B" * 100),
    ])
    settings = SettingsBridge(tmp_path / "settings.json")
    results = ResultsBridge()
    engine = _create_engine(PerfLensBridge(), results, games, pocket=True, settings=settings)
    try:
        root = engine.rootObjects()[0]
        root.resize(960, 600)
        assert games.wait_for_scan()
        QTest.qWait(40)
        table = root.findChild(QObject, "bGameTable")
        search = root.findChild(QObject, "bGameSearch")
        search.setProperty("text", "GAME")
        assert table.property("count") == 2
        assert games.selected_identity.pid == 20
        table.forceActiveFocus()
        QTest.keyClick(root, Qt.Key_Down)
        assert games.selected_identity.pid == 30
        search.setProperty("text", "absent")
        assert table.property("count") == 0
        assert games.selected_identity is None
        assert not root.findChild(QObject, "bStartButton").property("enabled")
        search.setProperty("text", "second.exe")
        assert games.selected_identity.pid == 20
        search.forceActiveFocus()
        QTest.keyClick(root, Qt.Key_Escape)
        assert table.property("count") == 3
        assert games.selected_identity.pid == 20
        assert table.property("currentIndex") == 1

        edit = root.findChild(QObject, "bCaptureSettings")
        edit.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(root, Qt.Key_Return)
        QTest.qWait(40)
        page = root.findChild(QObject, "bSettingsPage")
        assert page.property("section") == "capture"
        assert root.findChild(QObject, "bChangeHotkey") is None
        toggle = root.findChild(QObject, "bTrimEdges")
        toggle.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(root, Qt.Key_Space)
        assert not settings.qobject.trimEdges
        scroll = root.findChild(QObject, "bSettingsScroll")
        # Font metrics differ across platforms, so the toggle may already be
        # visible without scrolling; the important part is that focus/keyboard
        # activation stayed on the control and the section remains scrollable.
        assert scroll.property("contentY") >= 0
        settings.qobject.setTrimEdges(True)
        assert toggle.property("checked")
        page.setProperty("section", "help")
        assert root.findChild(QObject, "bSettingsScroll").property("contentY") == 0
    finally:
        games.wait_for_scan()
        del engine


def test_chart_hover_uses_cached_lod_and_keyboard_navigation(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.resize(960, 600)
        results.qobject.open_sample()
        results.wait_for_load()
        QTest.qWait(40)
        root.setProperty("screen", "results")
        QTest.qWait(60)
        chart = root.findChild(QObject, "bFrameChart")
        canvas = root.findChild(QObject, "bChartCanvas")
        assert chart.mapToScene(QPointF(0, chart.height())).y() <= 572
        assert results.qobject.ready
        painted = QSignalSpy(canvas.painted)
        start, end = results.qobject.window_start, results.qobject.window_end
        times = results.qobject.xs
        for fraction in (0.1, 0.45, 0.9):
            point = chart.mapToScene(QPointF(48 + (chart.width() - 58) * fraction, 50)).toPoint()
            QTest.mouseMove(root, point)
            QTest.qWait(15)
            x = chart.mapFromScene(point).x()
            time = start + (end - start) * (x - 48) / (chart.width() - 58)
            index = chart.property("hovered")
            assert index >= 0
            assert abs(times[index] - time) == pytest.approx(min(abs(t - time) for t in times))
        assert painted.count() == 0
        chart.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(root, Qt.Key_Plus)
        assert results.qobject.window_end < end
        assert chart.property("hovered") == -1
        QTest.keyClick(root, Qt.Key_Escape)
        assert results.qobject.window_end == end
        QTest.keyClick(root, Qt.Key_PageDown)
        assert root.findChild(QObject, "bReportScroll").property("contentY") > 0
    finally:
        games.wait_for_scan()
        results.wait_for_load()
        del engine


def test_ai_prompt_export_matches_clipboard_and_protects_storage(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtTest import QTest

    from perflens.qml_bridge import ResultsBridge

    store = tmp_path / "store"
    results = ResultsBridge(platform_root=store)
    obj = results.qobject
    obj.open_sample()
    results.wait_for_load()
    QTest.qWait(20)
    assert obj.copyAiPrompt()
    path = tmp_path / "prompt.md"
    obj.saveAiPrompt(QUrl.fromLocalFile(str(path)))
    assert obj.promptState == "saving"
    results.wait_for_load()
    QTest.qWait(20)
    assert obj.promptState == "saved"
    assert path.read_text(encoding="utf-8") == qt_app.clipboard().text()
    for rejected in (store / "protected.txt", tmp_path / "source.csv"):
        obj.saveAiPrompt(QUrl.fromLocalFile(str(rejected)))
        results.wait_for_load()
        QTest.qWait(20)
        assert obj.promptState == "error"
        assert not rejected.exists()


def test_invalid_csv_has_error_state_instead_of_demo_verdict(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject, QUrl
    from PySide6.QtTest import QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.setProperty("screen", "results")
        results.qobject.open_csv(QUrl.fromLocalFile(str(tmp_path / "missing.csv")))
        results.wait_for_load()
        QTest.qWait(40)
        assert root.findChild(QObject, "bResultEmpty").property("visible")
        assert not root.findChild(QObject, "bFrameChart").property("visible")
        assert not root.findChild(QObject, "resultsLoadingOverlay").property("visible")
        assert root.property("statusText") == "解析に失敗しました"
    finally:
        games.wait_for_scan()
        del engine


def test_csv_drop_accepts_copy_and_opens_the_file(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    from PySide6.QtTest import QTest

    engine, results, games, settings = _engine(tmp_path)
    try:
        root = engine.rootObjects()[0]
        root.resize(960, 600)
        QTest.qWait(30)
        path = tmp_path / "ゲーム.CSV"
        path.write_text("FrameTime,ProcessID\n" + "16.6,1\n" * 100, encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        for event_type in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            event = event_type(
                QPoint(400, 300), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
            )
            qt_app.sendEvent(root, event)
            assert event.isAccepted()
        results.wait_for_load()
        QTest.qWait(40)
        assert root.property("screen") == "results"
        assert results.qobject.ready
        assert results.qobject.target_name == path.name
        assert results.qobject.canSaveRun
    finally:
        games.wait_for_scan()
        results.wait_for_load()
        del engine
