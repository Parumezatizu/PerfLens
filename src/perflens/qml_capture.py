"""Live capture orchestration for the Qt Quick (pocket) shell.

The Windows-specific pieces are imported lazily inside the worker controller so
Linux test runs never touch PresentMon or Win32 APIs. State changes and the
final ``SessionResult`` are delivered on the Qt main thread.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock
from typing import Any, Callable, Protocol
from uuid import uuid4

from .processes import ProcessIdentity
from .settings import available_presets, default_preset

LOGGER = logging.getLogger(__name__)


class CaptureBridgeError(RuntimeError):
    """A capture could not be started or stopped through the bridge."""


# Mirrors the Tk presets; labels stay short for the capsule row.
CAPTURE_PRESETS: tuple[tuple[str, str], ...] = (
    ("standard", "軽量"),
    ("compatibility", "旧環境"),
    ("stutter_light", "WPR診断"),
)


def available_capture_presets() -> tuple[tuple[str, str], ...]:
    allowed = set(available_presets())
    return tuple(item for item in CAPTURE_PRESETS if item[0] in allowed)

FRAME_GENERATION_LABELS: tuple[tuple[str, str], ...] = (
    ("unknown", "不明"),
    ("on", "あり"),
    ("off", "なし"),
)

# Shown on RTSS results: the capture method itself limits what the analysis
# can conclude, so the report states the missing evidence explicitly.
_RTSS_METHOD_LIMITATION = (
    "計測方法がRTSSのため、CPU/GPUの負荷（Busy時間・使用率）は取得できません。"
    "ボトルネックの原因特定はできず、FPS/フレーム時間の記録が根拠です。"
)


class CaptureController(Protocol):
    """Minimal surface the bridge needs; the Windows controller implements it."""

    def start(
        self,
        identity: ProcessIdentity,
        *,
        frame_generation: str = "unknown",
        preset_id: str = "standard",
        edge_trim_seconds: float = 0.0,
    ) -> Any: ...

    def stop(self, handle: Any, *, timeout_seconds: float = 10.0) -> Any: ...


class WindowsCaptureController:
    """Build the PresentMon orchestrator lazily on the worker thread."""

    def __init__(self) -> None:
        self._orchestrator: Any = None
        self._handle: Any = None

    def start(
        self,
        identity: ProcessIdentity,
        *,
        frame_generation: str = "unknown",
        preset_id: str = "standard",
        edge_trim_seconds: float = 0.0,
    ) -> Any:
        from .artifact_store import FilesystemArtifactStore
        from .automation import get_capture_preset
        from .cli import _find_bundled_presentmon
        from .collector import PresentMonCliCollector
        from .processes import WindowsProcessProvider
        from .session import (
            SessionOrchestrator,
            default_platform_root,
            default_session_root,
        )

        bundle = _find_bundled_presentmon()
        collector = PresentMonCliCollector(
            bundle.executable_path,
            expected_sha256=bundle.sha256,
            component_version=bundle.version,
            upstream_tag=bundle.upstream_tag,
            upstream_commit=bundle.commit,
        )
        try:
            preset = get_capture_preset(preset_id)
        except Exception:
            preset = get_capture_preset(default_preset())
        provider = WindowsProcessProvider()
        resolved = _resolve_live_identity(provider, identity)
        if resolved is None:
            raise CaptureBridgeError(
                "選択したプロセスを再確認できません。ゲームを起動して候補を更新してください"
            )
        self._orchestrator = SessionOrchestrator(
            default_session_root(),
            provider,
            collector,
            platform_store=FilesystemArtifactStore(default_platform_root()),
            capture_preset=preset,
        )
        self._handle = self._orchestrator.start(
            resolved,
            frame_generation=frame_generation,
            edge_trim_seconds=edge_trim_seconds,
        )
        return self._handle

    def stop(self, handle: Any, *, timeout_seconds: float = 10.0) -> Any:
        if self._orchestrator is None or self._handle is not handle:
            raise CaptureBridgeError("有効な計測セッションがありません")
        return self._orchestrator.stop(handle, timeout_seconds=timeout_seconds)


def _resolve_live_identity(provider: Any, identity: ProcessIdentity) -> ProcessIdentity | None:
    """Resolve a stale picker entry to the same executable's current process.

    The candidate list can be minutes old while the game is restarted (new PID
    and start time). Re-resolve by executable path before failing the capture,
    so pressing Start after a game restart still works.
    """

    try:
        if provider.validate_identity(identity):
            return identity
    except Exception:
        pass
    try:
        candidates = provider.list_candidates(include_low_confidence=True)
    except Exception:
        return None
    target_path = (identity.executable_path or "").replace("/", "\\").casefold()
    target_name = identity.name.casefold()
    matches = []
    for candidate in candidates:
        path = (candidate.identity.executable_path or "").replace("/", "\\").casefold()
        if target_path:
            if path == target_path:
                matches.append(candidate)
        elif candidate.identity.name.casefold() == target_name:
            matches.append(candidate)
    if not matches and not target_path:
        name_matches = [
            candidate for candidate in candidates
            if candidate.identity.name.casefold() == target_name
        ]
        if len(name_matches) == 1:
            matches = name_matches
    if not matches:
        return None
    matches.sort(
        key=lambda candidate: (
            candidate.is_foreground,
            candidate.is_visible,
            candidate.score,
            -candidate.identity.pid,
        ),
        reverse=True,
    )
    return matches[0].identity


def _select_backend(setting: str) -> str:
    """Resolve the persisted mode (auto/presentmon/rtss) to a backend.

    Auto stays PresentMon in every case: RTSS is the lower-reliability
    fallback and is only used when the user selects it explicitly. When
    PresentMon fails (anti-cheat blocks ETW), the capture-failure guidance
    points at the manual RTSS switch instead of switching silently.
    """

    if setting == "presentmon" or setting == "rtss":
        return setting
    return "presentmon"


def _rtss_path() -> Path | None:
    roots = (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
    )
    for root in roots:
        if not root:
            continue
        candidate = Path(root) / "RivaTuner Statistics Server" / "RTSS.exe"
        if candidate.is_file():
            return candidate
    return None


def _rtss_is_available() -> bool:
    try:
        from .rtss import rtss_available

        return bool(rtss_available())
    except Exception:
        return False


def _is_elevated() -> bool:
    """Whether this process can start a PresentMon ETW session."""

    if sys.platform != "win32":
        return True
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class CaptureBridge:
    """Expose capture state and actions to QML.

    ``identity_provider`` returns the currently selected game candidate, and
    ``results`` receives the completed ``SessionResult`` through
    ``load_session`` so the result screen can render it.
    """

    def __init__(
        self,
        identity_provider: Callable[[], ProcessIdentity | None],
        results: Any,
        *,
        controller_factory: Callable[[], CaptureController] | None = None,
        prepare_delay_ms: int = 700,
        settings: object | None = None,
    ) -> None:
        from PySide6.QtCore import (
            QObject,
            Property,
            QRunnable,
            QThreadPool,
            QTimer,
            Qt,
            Signal,
            Slot,
        )

        self._identity_provider = identity_provider
        self._results = results
        if controller_factory is not None:
            self._factory: Callable[[], CaptureController] | None = controller_factory
        elif sys.platform == "win32":
            self._factory = WindowsCaptureController
        else:
            self._factory = None

        factory = self._factory
        settings_sink = settings
        identity_lookup = self._identity_provider
        results_sink = self._results
        prepare_delay = max(0, int(prepare_delay_ms))

        class _StartJob(QRunnable):
            def __init__(
                self, controller: CaptureController, identity: ProcessIdentity,
                preset_id: str, frame_generation: str, edge_trim_seconds: float,
                closing: Event, handoff: Callable[[Any], bool], done,
            ) -> None:
                super().__init__()
                self.controller = controller
                self.identity = identity
                self.preset_id = preset_id
                self.frame_generation = frame_generation
                self.edge_trim_seconds = edge_trim_seconds
                self.closing = closing
                self.handoff = handoff
                self.done = done

            def run(self) -> None:
                if self.closing.is_set():
                    return
                try:
                    handle = self.controller.start(
                        self.identity,
                        preset_id=self.preset_id,
                        frame_generation=self.frame_generation,
                        edge_trim_seconds=self.edge_trim_seconds,
                    )
                except Exception as exc:
                    LOGGER.exception("Capture start failed")
                    self.done.emit(exc)
                else:
                    if self.handoff(handle):
                        self.done.emit(None)
                    else:
                        _stop_for_shutdown(self.controller, handle)

        def _stop_for_shutdown(controller: CaptureController, handle: Any) -> None:
            try:
                controller.stop(handle, timeout_seconds=5.0)
            except Exception:
                LOGGER.exception("Could not stop the capture during shutdown")

        class _StopJob(QRunnable):
            def __init__(self, controller: CaptureController, handle: Any, done) -> None:
                super().__init__()
                self.controller = controller
                self.handle = handle
                self.done = done

            def run(self) -> None:
                if self.done is None:
                    _stop_for_shutdown(self.controller, self.handle)
                    return
                try:
                    result = self.controller.stop(self.handle)
                except Exception as exc:
                    LOGGER.exception("Capture stop failed")
                    self.done.emit(None, exc)
                else:
                    self.done.emit(result, None)

        class _Bridge(QObject):
            stateChanged = Signal()
            messageChanged = Signal()
            elapsedChanged = Signal()
            completed = Signal()
            restoreRequested = Signal()
            _startDone = Signal(object)
            _stopDone = Signal(object, object)
            _stopRequested = Signal()

            def __init__(self) -> None:
                super().__init__()
                self._state = "idle"
                self._message = ""
                self._elapsed = 0
                self._target = ""
                self._preset_id = default_preset()
                if settings_sink is not None:
                    try:
                        configured = str(settings_sink.qobject.property("preset") or "")
                        if configured in set(available_presets()):
                            self._preset_id = configured
                    except (AttributeError, TypeError, ValueError):
                        pass
                self._frame_generation = "unknown"
                self._pending_identity: ProcessIdentity | None = None
                self._focus_warning = ""
                self._controller: CaptureController | None = None
                self._handle: Any = None
                self._closing = Event()
                self._start_lock = Lock()
                self._started_handle: Any = None
                self._hotkey: Any = None
                self._hotkey_active = False
                self._rtss_mode = False
                self._rtss_recorder: Any = None
                self._rtss_identity: ProcessIdentity | None = None
                self._pool = QThreadPool(self)
                self._timer = QTimer(self)
                self._timer.setInterval(1000)
                self._timer.timeout.connect(self._tick)
                self._startDone.connect(self._finish_start, Qt.ConnectionType.QueuedConnection)
                self._stopDone.connect(self._finish_stop, Qt.ConnectionType.QueuedConnection)
                self._stopRequested.connect(self.stop, Qt.ConnectionType.QueuedConnection)

            @Property(str, notify=stateChanged)
            def state(self) -> str:
                return self._state

            @Property(str, notify=messageChanged)
            def message(self) -> str:
                return self._message

            @Property(bool, constant=True)
            def elevated(self) -> bool:
                return _is_elevated()

            @Property(bool, constant=True)
            def rtssAvailable(self) -> bool:
                return _rtss_is_available()

            @Property(bool, constant=True)
            def rtssInstalled(self) -> bool:
                return _rtss_path() is not None

            @Property(str, notify=stateChanged)
            def effectiveBackend(self) -> str:
                return self._capture_backend()

            @Slot()
            def launchRtss(self) -> None:
                path = _rtss_path()
                if path is None:
                    self._set_message(
                        "RTSSが見つかりません。ダウンロードしてインストールしてください。"
                    )
                    return
                try:
                    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                    )
                    subprocess.Popen(
                        [str(path)], cwd=str(path.parent), creationflags=flags
                    )
                except OSError as exc:
                    self._set_message(f"RTSSを起動できませんでした: {exc}")
                    return
                self._set_message(
                    "RTSSを起動しました。ゲーム内にOSDが表示されることを確認してください。"
                )

            @Slot()
            def openRtssDownload(self) -> None:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices

                QDesktopServices.openUrl(
                    QUrl("https://www.msi.com/Landing/afterburner/graphics-cards")
                )

            @Slot()
            def relaunchAsAdministrator(self) -> None:
                if sys.platform != "win32":
                    return
                from .qml_app import _relaunch_elevated

                if not _relaunch_elevated():
                    self._set_message(
                        "管理者として再起動できませんでした。"
                        "右クリック→「管理者として実行」で起動してください。"
                    )
                    return
                from PySide6.QtGui import QGuiApplication

                app = QGuiApplication.instance()
                if app is not None:
                    app.quit()

            @Property(int, notify=elapsedChanged)
            def elapsed_seconds(self) -> int:
                return self._elapsed

            @Property(str, notify=elapsedChanged)
            def elapsed_text(self) -> str:
                minutes, seconds = divmod(self._elapsed, 60)
                hours, minutes = divmod(minutes, 60)
                if hours:
                    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                return f"{minutes:02d}:{seconds:02d}"

            @Property(bool, notify=stateChanged)
            def supported(self) -> bool:
                return factory is not None

            @Property(bool, notify=stateChanged)
            def can_start(self) -> bool:
                return (
                    not self._closing.is_set()
                    and self._state in {"idle", "done", "error"}
                    and self.supported
                )

            @Property(bool, notify=stateChanged)
            def can_stop(self) -> bool:
                return not self._closing.is_set() and self._state == "capturing"

            @Property(bool, notify=stateChanged)
            def hotkeyActive(self) -> bool:
                return self._hotkey_active

            @Property(str, notify=stateChanged)
            def target_label(self) -> str:
                return self._target

            @Property(str, notify=stateChanged)
            def hotkey_label(self) -> str:
                if settings_sink is not None:
                    label = settings_sink.qobject.property("stopHotkeyLabel")
                    if label:
                        return label
                return "Ctrl+Shift+F12"

            @Property("QVariantList", constant=True)
            def presets(self):
                return [{"id": preset_id, "label": label} for preset_id, label in available_capture_presets()]

            @Property(int, notify=stateChanged)
            def presetIndex(self) -> int:
                ids = [preset_id for preset_id, _ in available_capture_presets()]
                return ids.index(self._preset_id) if self._preset_id in ids else 0

            @Property(int, notify=stateChanged)
            def frameGenerationIndex(self) -> int:
                ids = [value for value, _ in FRAME_GENERATION_LABELS]
                return ids.index(self._frame_generation) if self._frame_generation in ids else 0

            @Property(str, notify=stateChanged)
            def frameGenerationLabel(self) -> str:
                for value, label in FRAME_GENERATION_LABELS:
                    if value == self._frame_generation:
                        return label
                return "不明"

            @Slot(int)
            def setFrameGeneration(self, index: int) -> None:
                if self._state in {"starting", "capturing", "stopping"}:
                    return
                if 0 <= index < len(FRAME_GENERATION_LABELS):
                    self._frame_generation = FRAME_GENERATION_LABELS[index][0]
                    self.stateChanged.emit()

            @Slot(int)
            def setPreset(self, index: int) -> None:
                if self._state in {"starting", "capturing", "stopping"}:
                    return
                choices = available_capture_presets()
                if 0 <= index < len(choices):
                    self._preset_id = choices[index][0]
                    self.stateChanged.emit()

            def _set_state(self, state: str) -> None:
                if state != self._state:
                    self._state = state
                    self.stateChanged.emit()

            def _set_message(self, message: str) -> None:
                if message != self._message:
                    self._message = message
                    self.messageChanged.emit()

            def _tick(self) -> None:
                self._elapsed += 1
                self.elapsedChanged.emit()

            @Slot()
            def start(self) -> None:
                if not self.can_start:
                    return
                identity = identity_lookup()
                if identity is None:
                    self._set_state("error")
                    self._set_message("計測するゲーム候補を選択してください。")
                    return
                if self._capture_backend() == "rtss":
                    self.start_rtss()
                    return
                if factory is None:
                    self._set_state("error")
                    self._set_message("ライブ計測はWindows専用です。")
                    return
                self._target = identity.name
                self._elapsed = 0
                self._set_state("starting")
                self._set_message("PresentMonを起動しています…")
                self._queue_start(identity)

            def _capture_backend(self) -> str:
                setting = "auto"
                if settings_sink is not None:
                    try:
                        setting = str(settings_sink.qobject.property("captureBackend") or "auto")
                    except Exception:
                        setting = "auto"
                return _select_backend(setting)

            @Slot()
            def start_rtss(self) -> None:
                if not self.can_start:
                    return
                identity = identity_lookup()
                if identity is None:
                    self._set_state("error")
                    self._set_message("RTSSで計測するゲームを選択してください。")
                    return
                try:
                    from .rtss import RtssRecorder

                    recorder = RtssRecorder(identity.pid)
                    recorder.start()
                except Exception as exc:
                    self._set_state("error")
                    self._set_message(f"RTSS計測を開始できません: {exc}")
                    return
                self._rtss_recorder = recorder
                self._rtss_identity = identity
                self._rtss_mode = True
                self._target = identity.name
                self._elapsed = 0
                self._set_state("capturing")
                self._set_message(
                    "RTSS（低信頼のフォールバック）で計測中です。CPU/GPU負荷は取得できません"
                    "（FPS/フレーム時間のみ）。停止はボタンかホットキーで行います。"
                )
                self._start_hotkey()
                self._timer.start()

            def _stop_rtss(self) -> None:
                self._timer.stop()
                self._stop_hotkey()
                self._set_state("stopping")
                self._set_message("RTSSのフレーム時間を解析しています…")
                recorder = self._rtss_recorder
                identity = self._rtss_identity
                self._rtss_recorder = None
                self._rtss_identity = None
                self._rtss_mode = False
                if recorder is None or identity is None:
                    self._set_state("error")
                    self._set_message("RTSS計測の状態が不正です。")
                    return
                try:
                    frames = recorder.stop()
                except Exception as exc:
                    self._set_state("error")
                    self._set_message(f"RTSSの停止に失敗しました: {exc}")
                    return
                recorder_error = getattr(recorder, "error", None)
                if len(frames) < 2:
                    self._set_state("error")
                    self._set_message(
                        recorder_error
                        or "RTSSからフレーム時間を取得できませんでした。"
                        "RTSSのOSDがゲーム内に表示されているか確認してください。"
                    )
                    return
                try:
                    from .rtss import trim_frame_edges, write_csv
                    from .session import default_platform_root

                    trim = self._edge_trim_seconds()
                    if trim:
                        frames = trim_frame_edges(frames, trim)
                    directory = default_platform_root() / "rtss"
                    directory.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    path = directory / f"rtss-{identity.pid}-{stamp}-{uuid4().hex[:8]}.csv"
                    write_csv(path, identity.name, identity.pid, frames)
                except Exception as exc:
                    self._set_state("error")
                    self._set_message(f"RTSS結果を保存できません: {exc}")
                    return
                environment = None
                note = (
                    "RTSS計測（低信頼のフォールバック）: CPU/GPUのBusy時間は取得できません。"
                    "FPS・フレーム時間のみを解析しています。"
                )
                if recorder_error:
                    note = f"{note} 警告: 計測中に問題が発生しました ({recorder_error})"

                def _collect_environment():
                    try:
                        from .environment import collect_environment

                        return collect_environment(
                            identity=identity,
                            session_root=directory,
                            cpu_busy_percent=None,
                        )
                    except Exception:
                        LOGGER.exception("Environment collection for RTSS failed")
                        return None

                started = results_sink.load_csv_async(
                    str(path),
                    environment_loader=_collect_environment,
                    method_limitation=_RTSS_METHOD_LIMITATION,
                    note=note,
                    on_finished=self._rtss_load_finished,
                )
                if not started:
                    self._set_state("error")
                    self._set_message("RTSS結果を表示できませんでした。")

            def _rtss_load_finished(self, success: bool, error: str) -> None:
                if success:
                    self._set_state("done")
                    self._set_message("RTSS計測の解析が完了しました。")
                    self.completed.emit()
                else:
                    self._set_state("error")
                    detail = f" ({error})" if error else ""
                    self._set_message(f"RTSS結果を表示できませんでした{detail}。")

            def _begin_start(self) -> None:
                if self._state != "starting" or self._pending_identity is None or factory is None:
                    return
                identity = self._pending_identity
                if sys.platform == "win32":
                    try:
                        from .winutils import is_process_foreground

                        if not is_process_foreground(identity.pid):
                            self._focus_warning = (
                                "計測開始時にゲームが前面にありませんでした。"
                                "結果は前面遷移の影響を含む可能性があります。"
                            )
                    except Exception:
                        LOGGER.exception("Foreground check failed")
                self._set_message("PresentMonを起動しています…")
                self._queue_start(identity)

            def _queue_start(self, identity: ProcessIdentity) -> None:
                if self._closing.is_set() or factory is None:
                    return
                self._controller = factory()
                self._pool.start(_StartJob(
                    self._controller, identity, self._preset_id,
                    self._frame_generation, self._edge_trim_seconds(),
                    self._closing, self._handoff_started_handle, self._startDone,
                ))

            def _handoff_started_handle(self, handle: Any) -> bool:
                # Shutdown can take ownership even when Qt never delivers the
                # queued start notification.
                with self._start_lock:
                    if self._closing.is_set():
                        return False
                    self._started_handle = handle
                    return True

            @Slot(object)
            def _finish_start(self, error: object) -> None:
                if self._closing.is_set():
                    return
                if error is not None:
                    self._controller = None
                    self._set_state("error")
                    self._set_message(f"計測を開始できません: {error}")
                    return
                with self._start_lock:
                    self._handle = self._started_handle
                    self._started_handle = None
                self._elapsed = 0
                self._start_hotkey()
                self._timer.start()
                self._set_state("capturing")
                self.elapsedChanged.emit()
                if not self.can_stop:
                    return
                message = "計測中です。ゲームを操作し、停止はボタンかホットキーで行います。"
                stop_enabled = settings_sink is None or settings_sink.qobject.property(
                    "stopHotkeyEnabled"
                )
                if sys.platform == "win32" and stop_enabled and not self._hotkey_active:
                    message += "（ホットキーを登録できませんでした。ボタンで停止してください）"
                    self.restoreRequested.emit()
                self._set_message(message)

            def _edge_trim_seconds(self) -> float:
                from .settings import CAPTURE_EDGE_TRIM_SECONDS

                if settings_sink is not None and settings_sink.qobject.property("trimEdges"):
                    return CAPTURE_EDGE_TRIM_SECONDS
                return 0.0

            def _start_hotkey(self) -> None:
                if sys.platform != "win32":
                    return
                if settings_sink is not None and not settings_sink.qobject.property(
                    "stopHotkeyEnabled"
                ):
                    return
                try:
                    from .winutils import WindowsStopHotkey

                    self._hotkey = WindowsStopHotkey(lambda: self._stopRequested.emit())
                    self._hotkey_active = bool(self._hotkey.start())
                    if not self._hotkey_active:
                        self._hotkey = None
                except Exception:
                    LOGGER.exception("Stop hotkey could not be registered")
                    self._hotkey = None
                    self._hotkey_active = False

            def _stop_hotkey(self) -> None:
                self._hotkey_active = False
                if self._hotkey is not None:
                    try:
                        self._hotkey.stop()
                    finally:
                        self._hotkey = None

            @Slot()
            def stop(self) -> None:
                if not self.can_stop:
                    return
                if self._rtss_mode:
                    self._stop_rtss()
                    return
                if self._controller is None:
                    return
                job = _StopJob(self._controller, self._handle, self._stopDone)
                self._handle = None
                self._timer.stop()
                self._stop_hotkey()
                self._set_state("stopping")
                self._set_message("PresentMonを停止し、CSVを解析しています…")
                self._pool.start(job)

            @Slot(object, object)
            def _finish_stop(self, result: object, error: object) -> None:
                if self._closing.is_set():
                    return
                self._controller = None
                self._handle = None
                self._pending_identity = None
                if error is not None:
                    self._set_state("error")
                    self._set_message(f"計測結果を取得できません: {error}")
                    return
                self._set_state("done")
                self._set_message("解析が完了しました。")
                try:
                    results_sink.load_session(result, self._focus_warning)
                except Exception as exc:
                    LOGGER.exception("Could not hand the session to the results bridge")
                    self._set_message(f"計測は完了しましたが表示できません: {exc}")
                    return
                self.completed.emit()

            def wait_for_work(self, timeout_ms: int = 15000) -> bool:
                return self._pool.waitForDone(timeout_ms)

            def shutdown(self) -> None:
                with self._start_lock:
                    if self._closing.is_set():
                        return
                    self._closing.set()
                    handle = self._started_handle
                    self._started_handle = None
                if handle is None:
                    handle = self._handle
                if self._controller is not None and handle is not None:
                    self._pool.start(_StopJob(self._controller, handle, None))
                self._controller = None
                self._handle = None
                self._timer.stop()
                self._stop_hotkey()
                if self._rtss_recorder is not None:
                    try:
                        self._rtss_recorder.stop()
                    except Exception:
                        LOGGER.exception("Could not stop the RTSS recorder during shutdown")
                    self._rtss_recorder = None
                    self._rtss_mode = False
                self.stateChanged.emit()

        self._impl = _Bridge()

    @property
    def qobject(self) -> Any:
        return self._impl

    def wait_for_work(self, timeout_ms: int = 15000) -> bool:
        return self._impl.wait_for_work(timeout_ms)

    def shutdown(self) -> None:
        self._impl.shutdown()
