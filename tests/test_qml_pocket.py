"""Shell defaults, CLI wiring and results-bridge tests.

The visual pocket shell was archived when the B command-palette UI became the
default; these tests keep the non-visual guarantees around the default Qt
Quick entry point.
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


def test_default_qml_shell_still_loads(qt_app) -> None:
    from PySide6.QtCore import QObject

    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_games import GamesBridge

    bridge, results = PerfLensBridge(), ResultsBridge()
    games = GamesBridge(read=lambda: [])
    engine = _create_engine(bridge, results, games, pocket=False)
    try:
        root = engine.rootObjects()[0]
        assert root.findChild(QObject, "gameList") is not None
        assert root.findChild(QObject, "csvDialog") is not None
    finally:
        games.wait_for_scan()
        results.wait_for_load()
        del engine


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

def test_windows_title_bar_color_helpers() -> None:
    from perflens.qml_app import _apply_windows_title_bar, _hex_colorref, _is_dark_color

    assert _hex_colorref("#0E1626") == 0x26160E
    assert _hex_colorref("f6f7f9") == 0xF9F7F6
    assert _hex_colorref("not-a-color") is None
    assert _hex_colorref(None) is None
    assert _is_dark_color("#0E1626") is True
    assert _is_dark_color("#F6F7F9") is False
    assert _is_dark_color(None) is True
    assert _apply_windows_title_bar(object(), {"bg": "#0E1626"}) is False

def test_elevation_helpers_are_safe_off_windows(monkeypatch) -> None:
    import sys

    from perflens.qml_app import _is_windows_elevated, _relaunch_elevated

    monkeypatch.setattr(sys, "platform", "linux")
    assert _is_windows_elevated() is False
    assert _relaunch_elevated() is False
    monkeypatch.setenv("PERFLENS_NO_ELEVATE", "1")
    assert _relaunch_elevated() is False


def test_explicit_qt_shells_require_qt(monkeypatch, capsys) -> None:
    from perflens import cli

    monkeypatch.setattr(cli, "_qt_available", lambda: False)
    for toolkit in ("qml", "b"):
        assert cli.main(["gui", "--toolkit", toolkit]) == 1
        assert ".[qt]" in capsys.readouterr().err
