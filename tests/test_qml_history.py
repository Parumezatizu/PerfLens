"""Pocket history bridge: rows, selection, open, and comparison mapping."""

from __future__ import annotations

from datetime import datetime, timezone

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


def _pump(app, predicate, timeout_ms: int = 5000) -> bool:
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtTest import QTest

    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < timeout_ms:
        app.processEvents()
        if predicate():
            return True
        QTest.qWait(5)
    return predicate()


def _item(run_id: str, name: str, *, raw: bool = True):
    from perflens.visualization import SessionBrowserItem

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
        has_raw_capture=raw,
        has_analysis=True,
    )


def _comparison():
    from perflens.comparison import MetricComparison
    from perflens.visualization import ComparisonView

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
    low = MetricComparison(
        key="one_percent_low_fps",
        unit="FPS",
        scope="run",
        definition_version="1",
        baseline_value=60.0,
        target_value=55.0,
        delta=-5.0,
        relative_delta=-0.083,
        baseline_evidence_artifact_ids=("a1",),
        target_evidence_artifact_ids=("a2",),
    )
    return ComparisonView("r1", "r2", True, (metric, low), ())


def test_comparison_rows_map_values_and_tone() -> None:
    from perflens.qml_history import comparison_rows

    rows = comparison_rows(_comparison())
    assert [row["label"] for row in rows] == ["平均FPS", "1% Low"]
    assert rows[0]["baseline"] == "80.00 FPS"
    assert rows[0]["delta"] == "+10.00 FPS"
    assert rows[0]["tone"] == "good"
    assert rows[1]["tone"] == "bad"


def test_history_bridge_lists_selects_opens_and_compares(qt_app) -> None:
    from perflens.qml_history import HistoryBridge

    opened: list[str] = []
    compared: list[tuple[str, str]] = []

    def comparator(ids):
        compared.append(ids)
        return _comparison()

    bridge = HistoryBridge(
        results=object(),
        browser_loader=lambda: ((_item("r1", "Game A"), _item("r2", "Game B"), _item("r3", "No Raw", raw=False)), 1),
        opener=lambda run_id: opened.append(run_id),
        comparator=comparator,
    )
    obj = bridge.qobject
    obj.refresh()
    assert _pump(qt_app, lambda: obj.property("count") == 3)
    assert "3件" in obj.property("status")
    assert "1件" in obj.property("status")

    obj.toggle(0)
    obj.toggle(1)
    assert obj.property("selectedCount") == 2
    assert obj.property("canCompare") is True

    obj.toggle(2)  # no Raw data: ignored, selection stays at 2
    assert obj.property("selectedCount") == 2

    obj.compare()
    assert _pump(qt_app, lambda: obj.property("comparisonVisible") is True)
    assert compared == [("r1", "r2")]
    assert obj.property("comparisonCompatible") is True
    from perflens.dpg_history import format_history_date

    date = format_history_date(datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc))
    title = obj.property("comparisonTitle")
    assert f"Game A ({date})" in title
    assert f"Game B ({date})" in title
    assert "3件の履歴" in obj.property("status")
    rows = obj.property("comparisonRows")
    assert rows[0]["label"] == "平均FPS"

    obj.dismissComparison()
    assert obj.property("comparisonVisible") is False
    assert obj.property("comparisonRows") == []

    obj.open(0)
    assert _pump(qt_app, lambda: opened == ["r1"])
    bridge.wait_for_work()


def test_history_bridge_reports_comparison_errors(qt_app) -> None:
    from perflens.qml_history import HistoryBridge

    def comparator(ids):
        raise RuntimeError("reanalysis failed")

    bridge = HistoryBridge(
        results=object(),
        browser_loader=lambda: ((_item("r1", "A"), _item("r2", "B")), 0),
        opener=lambda run_id: None,
        comparator=comparator,
    )
    obj = bridge.qobject
    obj.refresh()
    assert _pump(qt_app, lambda: obj.property("count") == 2)
    obj.toggle(0)
    obj.toggle(1)
    obj.compare()
    assert _pump(qt_app, lambda: "比較できません" in obj.property("status"))
    assert obj.property("comparisonVisible") is False
    bridge.wait_for_work()

def test_default_browser_uses_injected_root_and_full_limit(tmp_path, monkeypatch) -> None:
    from perflens import qml_history
    from perflens.artifact_store import FilesystemArtifactStore
    from perflens.domain import Environment, Run

    root = tmp_path / "platform"
    store = FilesystemArtifactStore(root)
    store.register_run(
        Run("run:rooted", environment_id="env:rooted"),
        environment=Environment("env:rooted", "Rooted Game"),
    )
    monkeypatch.setattr(
        "perflens.session.default_platform_root",
        lambda: (_ for _ in ()).throw(AssertionError("default platform root was used")),
    )

    items, skipped = qml_history._default_browser(root)

    assert [item.run_id for item in items] == ["run:rooted"]
    assert skipped == 0

    seen: list[int] = []
    original = FilesystemArtifactStore.list_manifests_lenient

    def spy(self, limit: int = 1000):
        seen.append(limit)
        return original(self, limit=limit)

    monkeypatch.setattr(FilesystemArtifactStore, "list_manifests_lenient", spy)
    qml_history._default_browser(root)
    assert seen == [10_000]


def test_history_bridge_uses_injected_platform_root(qt_app, tmp_path, monkeypatch) -> None:
    from perflens.artifact_store import FilesystemArtifactStore
    from perflens.domain import Environment, Run
    from perflens.qml_history import HistoryBridge

    root = tmp_path / "platform"
    store = FilesystemArtifactStore(root)
    store.register_run(
        Run("run:rooted", environment_id="env:rooted"),
        environment=Environment("env:rooted", "Rooted Game"),
    )
    monkeypatch.setattr(
        "perflens.session.default_platform_root",
        lambda: (_ for _ in ()).throw(AssertionError("default platform root was used")),
    )
    bridge = HistoryBridge(results=object(), platform_root=root)
    obj = bridge.qobject
    obj.refresh()
    assert _pump(qt_app, lambda: obj.property("count") == 1)
    assert "1件" in obj.property("status")
    bridge.wait_for_work()
