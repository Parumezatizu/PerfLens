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
