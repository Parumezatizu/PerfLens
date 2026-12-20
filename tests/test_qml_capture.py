"""Pocket capture bridge: state machine, hotkey gating, and QML wiring."""

from __future__ import annotations

from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace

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


def _identity():
    from perflens.processes import ProcessIdentity

    return ProcessIdentity(4242, "demo.exe", r"C:\Games\demo.exe")


def _demo_result():
    from perflens.analysis import AnalysisPipeline
    from perflens.diagnostics import BottleneckAnalyzer
    from perflens.presentation import build_demo_capture

    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    return SimpleNamespace(
        capture=capture,
        analysis=analysis,
        diagnostic=diagnostic,
        warnings=(),
        platform_manifest=None,
        paths=SimpleNamespace(session_id="session-1", capture_path=Path("demo.csv")),
    )


class _FakeController:
    def __init__(self, *, result=None, start_error=None, stop_error=None):
        self.result = result or _demo_result()
        self.start_error = start_error
        self.stop_error = stop_error
        self.started = []
        self.stopped = []

    def start(
        self, identity, *, frame_generation="unknown", preset_id="standard",
        edge_trim_seconds=0.0,
    ):
        self.started.append((identity, frame_generation, preset_id, edge_trim_seconds))
        if self.start_error is not None:
            raise self.start_error
        return "handle-1"

    def stop(self, handle, *, timeout_seconds=10.0):
        self.stopped.append(handle)
        if self.stop_error is not None:
            raise self.stop_error
        return self.result


class _FakeResults:
    def __init__(self):
        self.sessions = []

    def load_session(self, result, note=""):
        self.sessions.append(result)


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


def test_capture_bridge_transitions(qt_app) -> None:
    from perflens.qml_capture import CaptureBridge

    controller = _FakeController()
    results = _FakeResults()
    bridge = CaptureBridge(_identity, results, controller_factory=lambda: controller, prepare_delay_ms=0)
    obj = bridge.qobject

    assert obj.property("supported") is True
    assert obj.property("state") == "idle"
    assert obj.property("can_start") is True
    assert obj.property("hotkeyActive") is False

    obj.start()
    assert _pump(qt_app, lambda: obj.property("state") == "capturing")
    assert controller.started[0][0].pid == 4242
    assert controller.started[0][2] == "stutter_light"
    assert obj.property("target_label") == "demo.exe"
    assert obj.property("can_stop") is True
    assert obj.property("elapsed_text") == "00:00"

    obj.stop()
    assert _pump(qt_app, lambda: obj.property("state") == "done")
    assert controller.stopped == ["handle-1"]
    assert results.sessions == [controller.result]
    assert obj.property("can_start") is True

    bridge.wait_for_work()
    bridge.shutdown()


@pytest.mark.parametrize("close_while_entering_starting", [False, True])
def test_capture_shutdown_before_start_prevents_controller_start(qt_app, close_while_entering_starting) -> None:
    from perflens.qml_capture import CaptureBridge

    def unexpected_controller():
        pytest.fail("shutdown allowed creation of a capture controller")

    bridge = CaptureBridge(_identity, _FakeResults(), controller_factory=unexpected_controller)
    if close_while_entering_starting:
        bridge.qobject.stateChanged.connect(bridge.shutdown)
    else:
        bridge.shutdown()
    bridge.qobject.start()
    assert not bridge.qobject.property("can_start")
    assert bridge.wait_for_work()


def test_capture_shutdown_during_start_stops_on_start_worker(qt_app) -> None:
    from perflens.qml_capture import CaptureBridge

    entered = Event()
    release = Event()

    class BlockingController(_FakeController):
        def start(self, *args, **kwargs):
            self.start_thread = get_ident()
            entered.set()
            assert release.wait(5)
            return super().start(*args, **kwargs)

        def stop(self, *args, **kwargs):
            self.stop_thread = get_ident()
            return super().stop(*args, **kwargs)

    controller = BlockingController()
    results = _FakeResults()
    bridge = CaptureBridge(_identity, results, controller_factory=lambda: controller)
    bridge.qobject.start()
    try:
        assert entered.wait(5)
        assert bridge.qobject.property("state") == "starting"
        bridge.shutdown()
    finally:
        release.set()
        assert bridge.wait_for_work()
    qt_app.processEvents()
    assert controller.stopped == ["handle-1"]
    assert controller.stop_thread == controller.start_thread != get_ident()
    assert not bridge.qobject.property("can_stop")
    assert results.sessions == []


@pytest.mark.parametrize("deliver_notification", [False, True])
def test_capture_shutdown_stops_completed_start_once(qt_app, deliver_notification) -> None:
    from perflens.qml_capture import CaptureBridge

    controller = _FakeController()
    results = _FakeResults()
    bridge = CaptureBridge(_identity, results, controller_factory=lambda: controller)
    bridge.qobject.start()
    assert bridge.wait_for_work()
    assert bridge.qobject.property("state") == "starting"
    if deliver_notification:
        assert _pump(qt_app, lambda: bridge.qobject.property("state") == "capturing")

    bridge.shutdown()
    bridge.shutdown()
    assert bridge.wait_for_work()
    qt_app.processEvents()
    assert controller.stopped == ["handle-1"]
    assert not bridge.qobject.property("can_stop")
    assert results.sessions == []
    if not deliver_notification:
        assert bridge.qobject.property("state") != "capturing"


def test_capture_bridge_exposes_and_applies_presets(qt_app) -> None:
    from perflens.qml_capture import CaptureBridge

    controller = _FakeController()
    bridge = CaptureBridge(_identity, _FakeResults(), controller_factory=lambda: controller)
    obj = bridge.qobject
    assert [item["label"] for item in obj.property("presets")] == ["軽量", "旧環境", "WPR診断"]
    assert obj.property("presetIndex") == 2  # WPR diagnostics is the default
    obj.setPreset(0)
    assert obj.property("presetIndex") == 0
    obj.setPreset(2)
    obj.setFrameGeneration(1)
    assert obj.property("presetIndex") == 2
    assert obj.property("frameGenerationIndex") == 1
    assert obj.property("frameGenerationLabel") == "あり"
    obj.start()
    assert _pump(qt_app, lambda: obj.property("state") == "capturing")
    assert controller.started[0][1] == "on"
    assert controller.started[0][2] == "stutter_light"
    obj.setPreset(0)  # ignored while capturing
    assert obj.property("presetIndex") == 2
    obj.stop()
    assert _pump(qt_app, lambda: obj.property("state") == "done")
    bridge.wait_for_work()


def test_capture_bridge_requires_selection(qt_app) -> None:
    from perflens.qml_capture import CaptureBridge

    controller = _FakeController()
    bridge = CaptureBridge(lambda: None, _FakeResults(), controller_factory=lambda: controller, prepare_delay_ms=0)
    obj = bridge.qobject
    obj.start()
    assert obj.property("state") == "error"
    assert "選択" in obj.property("message")
    assert controller.started == []


def test_capture_bridge_reports_start_and_stop_errors(qt_app) -> None:
    from perflens.qml_capture import CaptureBridge

    failing_start = _FakeController(start_error=RuntimeError("bundle missing"))
    bridge = CaptureBridge(_identity, _FakeResults(), controller_factory=lambda: failing_start, prepare_delay_ms=0)
    obj = bridge.qobject
    obj.start()
    assert _pump(qt_app, lambda: obj.property("state") == "error")
    assert "bundle missing" in obj.property("message")

    failing_stop = _FakeController(stop_error=RuntimeError("collector stuck"))
    bridge2 = CaptureBridge(_identity, _FakeResults(), controller_factory=lambda: failing_stop, prepare_delay_ms=0)
    obj2 = bridge2.qobject
    obj2.start()
    assert _pump(qt_app, lambda: obj2.property("state") == "capturing")
    obj2.stop()
    assert _pump(qt_app, lambda: obj2.property("state") == "error")
    assert "collector stuck" in obj2.property("message")


def test_results_bridge_loads_session(qt_app) -> None:
    from perflens.qml_bridge import ResultsBridge

    results = ResultsBridge()
    results.load_session(_demo_result())
    assert _pump(qt_app, lambda: results.qobject.property("busy") is False)
    assert results.qobject.property("ready") is True
    assert results.qobject.property("title") != ""
    assert results.qobject.property("source") == "session-1"


def test_b_capture_button_starts_and_stops(qt_app, tmp_path) -> None:
    from PySide6.QtCore import QObject, QPointF, Qt
    from PySide6.QtTest import QTest

    from perflens import qml_games
    from perflens.processes import ProcessCandidate
    from perflens.qml_app import PerfLensBridge, _create_engine
    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_capture import CaptureBridge
    from perflens.qml_settings import SettingsBridge

    controller = _FakeController()
    candidate = ProcessCandidate(_identity(), "Demo Game", True, True, 90, ("visible window",))

    class Provider:
        def list_candidates(self, include_low_confidence=False):
            return (candidate,)

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(qml_games, "WindowsProcessProvider", Provider)
    monkeypatch.setattr(qml_games, "_monitor_filling_pids", lambda pids: set())
    try:
        bridge, results = PerfLensBridge(), ResultsBridge()
        games = qml_games.GamesBridge(read=qml_games._read_windows_games)
        settings = SettingsBridge(tmp_path / "settings.json")
        capture = CaptureBridge(
            lambda: games.selected_identity,
            results,
            controller_factory=lambda: controller,
            prepare_delay_ms=0,
            settings=settings,
        )
        engine = _create_engine(
            bridge, results, games, pocket=True, capture=capture, settings=settings
        )
        try:
            root = engine.rootObjects()[0]
            root.resize(960, 600)
            assert root.findChild(QObject, "bMeasurePage") is None
            # HomeScreen refreshes on load; refresh again and wait before selecting.
            games.qobject.refresh()
            assert games.wait_for_scan()
            assert _pump(qt_app, lambda: games.qobject.rowCount() > 0)
            games.qobject.select(0)
            qt_app.processEvents()
            assert games.selected_identity is not None
            button = root.findChild(QObject, "bStartButton")
            assert button is not None
            assert button.property("enabled") is True

            point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
            QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point)
            assert _pump(qt_app, lambda: capture.qobject.property("state") == "capturing")
            assert controller.started[0][3] == 5.0
            stop = root.findChild(QObject, "bStopButton")
            assert stop is not None and stop.property("visible")
            stop.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(root, Qt.Key_Return)
            assert _pump(qt_app, lambda: capture.qobject.property("state") == "done")
            assert _pump(qt_app, lambda: results.qobject.property("busy") is False)
            assert results.qobject.property("ready") is True
            assert _pump(qt_app, lambda: root.property("screen") == "results")
            assert _pump(qt_app, lambda: root.findChild(QObject, "bMeasurePage") is None)
        finally:
            capture.shutdown()
            capture.wait_for_work()
            games.wait_for_scan()
            results.wait_for_load()
            del engine
    finally:
        monkeypatch.undo()


def test_rtss_stop_loads_results_off_the_gui_thread(qt_app, tmp_path, monkeypatch) -> None:
    """Stopping an RTSS capture must not run analysis on the GUI thread."""

    from types import SimpleNamespace

    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_capture import _RTSS_METHOD_LIMITATION, CaptureBridge

    stopped: list[int] = []

    class _Recorder:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def start(self) -> None:
            pass

        def stop(self) -> list[float]:
            stopped.append(self.pid)
            return [16.6] * 300 + [400.0, 16.6, 16.6]

    monkeypatch.setattr("perflens.rtss.RtssRecorder", _Recorder)
    monkeypatch.setattr("perflens.session.default_platform_root", lambda: tmp_path)

    def _fake_collect_environment(*args, **kwargs):
        return SimpleNamespace(findings=())

    monkeypatch.setattr(
        "perflens.environment.collect_environment", _fake_collect_environment
    )

    results = ResultsBridge()
    bridge = CaptureBridge(
        lambda: _identity(), results,
        controller_factory=lambda: _FakeController(), prepare_delay_ms=0,
    )
    obj = bridge.qobject
    try:
        obj.start_rtss()
        assert obj.property("state") == "capturing"
        obj.stop()
        assert _pump(qt_app, lambda: obj.property("state") == "done")
        assert stopped == [4242]
        assert _pump(qt_app, lambda: results.qobject.property("busy") is False)
        assert results.qobject.property("ready") is True
        assert _RTSS_METHOD_LIMITATION in results.qobject.property("limitations")
        assert "低信頼のフォールバック" in results.qobject.property("note")
        assert results.qobject.property("environmentChecked") is True
        assert obj.property("message") == "RTSS計測の解析が完了しました。"
        assert list((tmp_path / "rtss").glob("rtss-*.csv"))
    finally:
        bridge.shutdown()
        bridge.wait_for_work()
        results.wait_for_load()


def test_rtss_stop_reports_load_failure(qt_app, tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from perflens.qml_bridge import ResultsBridge
    from perflens.qml_capture import CaptureBridge

    class _Recorder:
        def __init__(self, pid: int) -> None:
            pass

        def start(self) -> None:
            pass

        def stop(self) -> list[float]:
            return [16.6] * 10

    monkeypatch.setattr("perflens.rtss.RtssRecorder", _Recorder)
    monkeypatch.setattr("perflens.session.default_platform_root", lambda: tmp_path)
    monkeypatch.setattr(
        "perflens.environment.collect_environment",
        lambda *args, **kwargs: SimpleNamespace(findings=()),
    )

    def _boom(path):
        raise RuntimeError("no analysis")

    monkeypatch.setattr("perflens.qml_bridge._read_results", _boom)

    results = ResultsBridge()
    bridge = CaptureBridge(
        lambda: _identity(), results,
        controller_factory=lambda: _FakeController(), prepare_delay_ms=0,
    )
    obj = bridge.qobject
    try:
        obj.start_rtss()
        assert obj.property("state") == "capturing"
        obj.stop()
        assert _pump(qt_app, lambda: obj.property("state") == "error")
        assert "RTSS結果を表示できませんでした" in obj.property("message")
        assert results.qobject.property("ready") is False
    finally:
        bridge.shutdown()
        bridge.wait_for_work()
        results.wait_for_load()


def test_resolve_live_identity_replaces_stale_pid_for_same_executable() -> None:
    from perflens.processes import ProcessCandidate, ProcessIdentity
    from perflens.qml_capture import _resolve_live_identity

    stale = ProcessIdentity(100, "game.exe", r"C:\Games\game.exe")
    fresh = ProcessIdentity(200, "game.exe", r"C:\Games\game.exe")
    other = ProcessIdentity(300, "other.exe", r"C:\Other\other.exe")

    class Provider:
        def validate_identity(self, identity):
            return identity == fresh

        def list_candidates(self, include_low_confidence=False):
            return (
                ProcessCandidate(other, None, False, False, 25, ()),
                ProcessCandidate(fresh, "Game", True, True, 140, ("foreground window",)),
            )

    provider = Provider()
    assert _resolve_live_identity(provider, stale) == fresh
    assert _resolve_live_identity(provider, fresh) == fresh
    assert _resolve_live_identity(
        provider, ProcessIdentity(999, "missing.exe", r"C:\Games\missing.exe")
    ) is None
