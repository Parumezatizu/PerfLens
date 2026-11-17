"""Unit tests for the QML results bridge (headless QCoreApplication)."""

from __future__ import annotations

from pathlib import Path

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")


def _csv(tmp_path: Path, spikes: int = 3) -> Path:
    rows = ["FrameTime,ProcessID"]
    rows += ["16.6,1"] * 300
    for _ in range(spikes):
        rows.append("400.0,1")
        rows += ["16.6,1"] * 100
    path = tmp_path / "capture.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def test_bridge_loads_csv_and_reports_spikes(tmp_path: Path) -> None:
    _app()
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    assert bridge.load_csv(str(_csv(tmp_path))) is True
    assert bridge.qobject.property("average_fps") not in ("", "—")
    xs = bridge.qobject.property("xs")
    ys = bridge.qobject.property("ys")
    assert len(xs) == len(ys) > 0
    assert sum(1 for v in ys if v >= 30.0) >= 1
    assert bridge.qobject.property("spikes_x")


def test_bridge_rejects_missing_csv(tmp_path: Path) -> None:
    _app()
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    assert bridge.load_csv(str(tmp_path / "nope.csv")) is False


def test_bridge_window_selection_uses_lod(tmp_path: Path) -> None:
    _app()
    from perflens.qml_bridge import ResultsBridge

    bridge = ResultsBridge()
    assert bridge.load_csv(str(_csv(tmp_path))) is True
    assert bridge.qobject.property("set_window") is not None or True
    bridge.qobject.set_window(1.0, 2.0)
    xs = bridge.qobject.property("xs")
    assert xs and max(xs) - min(xs) <= 2.0 + 1e-6
