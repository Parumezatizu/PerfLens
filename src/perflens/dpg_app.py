"""Dear PyGui desktop frontend for PerfLens (game-launcher feel).

Same local-first core as the Tkinter UI (collection, analysis, history,
comparison, export); only the presentation layer differs.  Dear PyGui is
imported lazily so Linux checkouts and CI never need the package.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore
from .automation import builtin_capture_presets
from .bundle import BundleError
from .cli import _find_bundled_presentmon
from .collector import CaptureError, PresentMonCliCollector
from .processes import (
    ProcessCandidate,
    ProcessDiscoveryError,
    WindowsProcessProvider,
)
from .session import (
    SessionError,
    SessionOrchestrator,
    SessionResult,
    default_platform_root,
    default_session_root,
)
from .winutils import (
    CAPTURE_FOCUS_SETTLE_MS,
    WindowsStopHotkey,
    activate_process_window,
    is_process_foreground,
)
from .dpg_theme import PALETTE, build_fonts, build_theme
from .dpg_viewmodels import game_status_badge


PRESET_CHOICES = (
    ("ふつう", "standard", "ふだんの計測はこれ"),
    ("軽い", "compatibility", "古いPC・取りこぼしが多いとき"),
    ("くわしく", "stutter_light", "原因の手がかりがもっと欲しいとき（WPR）"),
)


def _dpg() -> Any:
    try:
        import dearpygui.dearpygui as dpg
    except ImportError as exc:
        raise RuntimeError(
            "Dear PyGuiがインストールされていません: python -m pip install -e '.[dpg]'"
        ) from exc
    return dpg


@dataclass
class _CaptureState:
    candidate: ProcessCandidate
    orchestrator: SessionOrchestrator
    preset_id: str
    frame_generation: str
    started_at: float = 0.0
    focus_warning: str | None = None


class DpgApp:
    """Dear PyGui frontend; all blocking work runs in worker threads."""

    def __init__(self, session_root: str | Path | None = None) -> None:
        self._session_root = Path(session_root or default_session_root()).expanduser()
        self._events: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._provider: WindowsProcessProvider | None = None
        self._candidates: tuple[ProcessCandidate, ...] = ()
        self._selected: ProcessCandidate | None = None
        self._include_low = False
        self._filter_text = ""
        self._preset_id = "standard"
        self._fg_on = False
        self._fg_touched = False
        self._capture: _CaptureState | None = None
        self._handle: Any = None
        self._capture_started_monotonic = 0.0
        self._last_result: SessionResult | None = None
        self._event_state: dict[str, Any] | None = None
        self._hotkey = WindowsStopHotkey(lambda: self._events.put(("hotkey_stop", None)))
        self._fonts: dict[str, Any] = {}
        self._screen = "home"
        self._stop_requested = False

    # -- bootstrap ------------------------------------------------------

    def run(self) -> int:
        dpg = _dpg()
        dpg.create_context()
        self._fonts = build_fonts()
        build_theme()
        dpg.create_viewport(title="PerfLens", width=1280, height=860)
        dpg.setup_dearpygui()
        with dpg.window(tag="__root__", no_title_bar=True, no_move=True, no_resize=True):
            pass
        self.show_home()
        dpg.show_viewport()
        try:
            while dpg.is_dearpygui_running():
                self._pump_events()
                self._tick()
                dpg.render_dearpygui_frame()
        finally:
            self._hotkey.stop()
            dpg.destroy_context()
        return 0

    def _tick(self) -> None:
        """Per-frame housekeeping: delayed capture start and elapsed clock."""

        if self._screen == "preparing" and self._capture is not None:
            if self._stop_requested:
                self._abort_pending_capture()
            elif time.monotonic() >= self._capture.started_at:
                self._begin_capture()
        elif self._screen == "measuring" and self._capture is not None and self._handle is not None:
            dpg = _dpg()
            if dpg.does_item_exist("__elapsed__"):
                elapsed = max(0.0, time.monotonic() - self._capture_started_monotonic)
                dpg.set_value("__elapsed__", f"計測中… {int(elapsed // 60)}:{int(elapsed % 60):02d}")

    def _abort_pending_capture(self) -> None:
        self._hotkey.stop()
        self._capture = None
        self._stop_requested = False
        self.show_home()

    def _begin_capture(self) -> None:
        """Start PresentMon after the game has had time to regain focus."""

        state = self._capture
        if state is None or self._screen != "preparing":
            return
        candidate = state.candidate
        if not is_process_foreground(candidate.identity.pid):
            state.focus_warning = (
                (state.focus_warning + " " if state.focus_warning else "")
                + "計測開始直前にゲームのフォーカスを確認できませんでした。"
                "この結果はフォーカス遷移の影響を含む可能性があります。"
            )
        try:
            self._handle = state.orchestrator.start_candidate(
                candidate,
                frame_generation=state.frame_generation,
            )
        except (BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._events.put(("capture_failed", exc))
            return
        self._capture_started_monotonic = time.monotonic()
        self._screen = "measuring"
        self._show_measuring(pending=False)
        self._events.put(("capture_started", self._handle))

    # -- main loop helpers ----------------------------------------------

    def _pump_events(self) -> None:
        try:
            while True:
                event, value = self._events.get_nowait()
                try:
                    self._dispatch(event, value)
                except Exception as exc:  # noqa: BLE001 - never strand the UI
                    self._show_error("エラー", str(exc))
        except queue.Empty:
            pass

    def _dispatch(self, event: str, value: Any) -> None:
        if event == "candidates":
            self._candidates = value if isinstance(value, tuple) else ()
            self._refresh_game_list()
        elif event == "candidates_failed":
            self._set_status(f"ゲーム一覧の取得に失敗しました: {value}")
        elif event == "capture_started":
            self._on_capture_started(value)
        elif event == "capture_failed":
            self._show_error("計測を開始できません", str(value))
            self.show_home()
        elif event == "hotkey_stop":
            self._request_stop()
        elif event == "capture_done":
            self._on_capture_done(value)
        elif event == "capture_error":
            self._show_error("計測に失敗しました", str(value))
            self.show_home()
        elif event == "csv_done":
            self._on_csv_done(value)
        elif event == "csv_failed":
            self._show_error("CSVを解析できません", str(value))
            self.show_home()
        elif event == "history_ready":
            from . import dpg_history as _history

            _history.show_browser(self, value)
        elif event == "history_run_ready":
            from . import dpg_history as _history

            _history.show_run(self, value)
        elif event == "compare_ready":
            from . import dpg_history as _history

            _history.show_compare(self, value)

    def _clear_root(self) -> None:
        dpg = _dpg()
        for child in dpg.get_item_children("__root__", 1):
            dpg.delete_item(child)

    # -- shared widgets --------------------------------------------------

    def _show_error(self, title: str, message: str) -> None:
        dpg = _dpg()
        if dpg.does_item_exist("__error_modal__"):
            dpg.delete_item("__error_modal__")
        with dpg.window(
            label=title,
            modal=True,
            show=False,
            tag="__error_modal__",
            width=560,
            no_resize=True,
        ):
            dpg.add_text(message, wrap=520)
            dpg.add_button(
                label="閉じる",
                callback=lambda: dpg.hide_item("__error_modal__"),
                width=-1,
            )
        dpg.show_item("__error_modal__")

    def _set_status(self, text: str) -> None:
        dpg = _dpg()
        if dpg.does_item_exist("__status__"):
            dpg.set_value("__status__", text)

    # -- home screen -----------------------------------------------------

    def show_home(self) -> None:
        self._screen = "home"
        self._capture = None
        self._handle = None
        dpg = _dpg()
        self._clear_root()
        with dpg.group(parent="__root__"):
            dpg.add_text("PerfLens", color=PALETTE["accent"])
            dpg.add_text("ゲームの重さを、やさしく測る。")
            dpg.add_input_text(
                label="",
                hint="ゲーム名でさがす",
                callback=lambda s, v: self._on_filter(v),
                width=-1,
            )
            with dpg.group(horizontal=True):
                dpg.add_button(label="更新", callback=lambda: self._refresh_candidates())
                dpg.add_checkbox(
                    label="見つからないゲームも表示",
                    callback=lambda s, v: self._on_low_conf(v),
                )
            with dpg.table(header_row=True, tag="__games__", height=320):
                dpg.add_table_column(label="ゲーム")
                dpg.add_table_column(label="いまの状態")
                dpg.add_table_column(label="")
            dpg.add_text("", tag="__status__")
            with dpg.group(horizontal=True):
                dpg.add_text("計測のしかた：")
                dpg.add_radio_button(
                    items=[label for label, _pid, _hint in PRESET_CHOICES],
                    default_value=next(
                        label for label, pid, _hint in PRESET_CHOICES if pid == self._preset_id
                    ),
                    horizontal=True,
                    callback=lambda s, v: self._on_preset_label(v),
                )
            dpg.add_checkbox(
                label="フレーム生成（DLSS / FSRなど）を使っている",
                default_value=self._fg_on,
                callback=lambda s, v: self._on_fg(v),
            )
            dpg.add_button(
                label="計測を開始",
                width=-1,
                height=64,
                callback=lambda: self._start_capture(),
            )
            with dpg.group(horizontal=True):
                dpg.add_button(label="履歴をみる", callback=lambda: self._show_history())
                dpg.add_button(label="CSVをひらく", callback=lambda: self._open_csv())
                dpg.add_button(label="サンプルで試す", callback=lambda: self._open_sample())
                dpg.add_button(label="使い方", callback=lambda: self._show_help())
        self._refresh_candidates()

    def _on_filter(self, value: str) -> None:
        self._filter_text = value or ""
        self._render_game_list()

    def _on_low_conf(self, value: bool) -> None:
        self._include_low = bool(value)
        self._refresh_candidates()

    def _on_preset_label(self, label: str) -> None:
        for item_label, preset_id, _hint in PRESET_CHOICES:
            if item_label == label:
                self._preset_id = preset_id
                return

    def _on_fg(self, value: bool) -> None:
        self._fg_on = bool(value)
        self._fg_touched = True

    def _refresh_candidates(self) -> None:
        def work() -> None:
            try:
                if self._provider is None:
                    self._provider = WindowsProcessProvider()
                candidates = self._provider.list_candidates(
                    include_low_confidence=self._include_low
                )
            except Exception as exc:  # noqa: BLE001 - provider failures are UI text
                self._events.put(("candidates_failed", exc))
            else:
                self._events.put(("candidates", candidates))

        threading.Thread(target=work, name="PerfLensDpgCandidates", daemon=True).start()

    def _refresh_game_list(self) -> None:
        self._render_game_list()

    def _render_game_list(self) -> None:
        dpg = _dpg()
        if not dpg.does_item_exist("__games__"):
            return
        dpg.delete_item("__games__", children_only=True)
        query = self._filter_text.casefold()
        shown = 0
        for candidate in self._candidates:
            name = candidate.identity.name
            title = candidate.window_title or ""
            if query and query not in name.casefold() and query not in title.casefold():
                continue
            shown += 1
            with dpg.table_row(parent="__games__"):
                dpg.add_text(f"{name}\n{title}" if title else name)
                dpg.add_text(
                    game_status_badge(
                        candidate.is_foreground, candidate.is_visible, title or None
                    )
                )
                dpg.add_button(
                    label="選ぶ",
                    callback=lambda s, v, u=candidate: self._select_candidate(u),
                )
        self._set_status(f"{shown}件のゲーム候補" if shown else "候補がありません。ゲームを起動して「更新」を押してください。")

    def _select_candidate(self, candidate: ProcessCandidate) -> None:
        self._selected = candidate
        self._set_status(f"選んだゲーム: {candidate.identity.name}（PID {candidate.identity.pid}）")

    # -- capture flow ----------------------------------------------------

    def _start_capture(self) -> None:
        from .collector import PresentMonCliCollector

        dpg = _dpg()
        candidate = self._selected
        if candidate is None:
            self._show_error("計測を開始できません", "先に一覧からゲームを選んでください。")
            return
        try:
            bundle = _find_bundled_presentmon()
            collector = PresentMonCliCollector(
                bundle.executable_path,
                expected_sha256=bundle.sha256,
                component_version=bundle.version,
                upstream_tag=bundle.upstream_tag,
                upstream_commit=bundle.commit,
            )
            platform_store = FilesystemArtifactStore(default_platform_root())
            presets = builtin_capture_presets()
            preset = {p.preset_id: p for p in presets}.get(self._preset_id)
            if preset is None:
                raise SessionError("計測設定が不正です")
            orchestrator = SessionOrchestrator(
                self._session_root,
                self._provider,
                collector,
                platform_store=platform_store,
                capture_preset=preset,
            )
        except (ArtifactStoreError, BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._show_error("計測を開始できません", str(exc))
            return
        frame_generation = (
            ("on" if self._fg_on else "off") if self._fg_touched else "unknown"
        )
        self._capture = _CaptureState(
            candidate=candidate,
            orchestrator=orchestrator,
            preset_id=self._preset_id,
            frame_generation=frame_generation,
        )
        if not self._hotkey.start():
            self._capture.focus_warning = (
                "停止用ホットキーを登録できませんでした。停止時はこの画面に戻ってください。"
            )
        activate_process_window(candidate.identity.pid)
        if hasattr(dpg, "minimize_viewport"):
            try:
                dpg.minimize_viewport()
            except Exception:
                pass
        self._capture.started_at = time.monotonic() + CAPTURE_FOCUS_SETTLE_MS / 1000.0
        self._screen = "preparing"
        self._show_measuring(pending=True)

    def _show_measuring(self, pending: bool = False) -> None:
        dpg = _dpg()
        self._clear_root()
        state = self._capture
        name = state.candidate.identity.name if state else "—"
        with dpg.group(parent="__root__"):
            dpg.add_text("計測のじゅんび" if pending else "計測しています", color=PALETTE["accent"])
            dpg.add_text(name)
            dpg.add_text(
                "ゲームの操作を続けてください。終わったらボタンを押します。"
                if not pending
                else "ゲームへフォーカスを戻しています…"
            )
            if state and state.focus_warning:
                dpg.add_text(state.focus_warning, color=PALETTE["warning"])
            dpg.add_text("", tag="__elapsed__")
            dpg.add_button(
                label="停止して結果をみる",
                width=-1,
                height=64,
                enabled=not pending,
                callback=lambda: self._request_stop(),
            )
            dpg.add_text("Ctrl + Shift + F12 でも停止できます", tag="__hotkey_hint__")

    def _request_stop(self) -> None:
        if self._capture is None or self._handle is None or self._stop_requested:
            # Before the collector handle exists there is nothing to stop yet.
            if self._capture is not None and self._handle is None:
                self._stop_requested = True
            return
        self._stop_requested = True
        self._set_status("解析しています…")
        orchestrator = self._capture.orchestrator
        handle = self._handle

        def work() -> None:
            try:
                result = orchestrator.stop(handle)
            except BaseException as exc:  # noqa: BLE001 - worker reports only
                self._events.put(("capture_error", exc))
            else:
                self._events.put(("capture_done", result))

        threading.Thread(target=work, name="PerfLensDpgStop", daemon=True).start()

    # -- worker event targets (main thread only) --------------------------

    def _on_capture_started(self, handle: Any) -> None:
        self._handle = handle

    def _on_capture_done(self, result: SessionResult) -> None:
        self._hotkey.stop()
        self._last_result = result
        self._stop_requested = False
        self._restore_window()
        from .dpg_results import show_results_for_session

        show_results_for_session(self, result)

    def _on_csv_done(self, value: Any) -> None:
        from .dpg_results import show_results_for_csv

        presentation, capture, analysis = value
        show_results_for_csv(self, presentation, capture, analysis.summary.stutter_threshold_ms)

    def _restore_window(self) -> None:
        dpg = _dpg()
        try:
            import ctypes as _ctypes

            user32 = _ctypes.WinDLL("user32", use_last_error=True)
            hwnd = user32.FindWindowW(None, "PerfLens")
            if hwnd:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        try:
            dpg.focus_viewport()
        except Exception:
            pass

    # -- CSV / sample / history / help entry points -----------------------

    def _open_csv(self) -> None:
        from .dpg_dialogs import open_csv_dialog

        open_csv_dialog(self)

    def _open_sample(self) -> None:
        from .presentation import build_demo_presentation

        try:
            presentation = build_demo_presentation()
        except Exception as exc:  # noqa: BLE001 - user-facing fallback
            self._show_error("サンプルを表示できません", str(exc))
            return
        from .dpg_results import show_results_for_presentation

        show_results_for_presentation(self, presentation, kind="sample")

    def _show_history(self) -> None:
        from .dpg_history import show_history

        show_history(self)

    def _show_help(self) -> None:
        from .dpg_dialogs import show_help

        show_help(self)


def run_dpg_gui(session_root: str | Path | None = None) -> int:
    """Start the Dear PyGui desktop UI (Windows primary target)."""

    return DpgApp(session_root).run()


if __name__ == "__main__":
    raise SystemExit(run_dpg_gui())
