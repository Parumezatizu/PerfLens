"""Simple, focus-conscious Tkinter desktop flow for PerfLens.

The GUI is intentionally a thin client of :mod:`perflens.session`.  It owns
presentation state and Windows focus behavior, while capture, persistence,
and analysis remain in the existing platform-independent contracts.
"""

from __future__ import annotations

import ctypes
import math
import os
import queue
import threading
from ctypes import wintypes
from datetime import datetime, time as datetime_time
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from .ai_export import AiPromptError, generate_reanalysis_ai_prompt
from .catalog import CatalogError, SQLiteCatalog
from .automation import (
    AutomationError,
    CapturePreset,
    build_comparison_export,
    build_run_export,
    builtin_capture_presets,
    write_json_export,
    write_text_export,
)
from .bundle import BundleError
from .cli import _find_bundled_presentmon
from .comparison import ComparisonInput, DeterministicComparisonEngine
from .collector import CaptureError, PresentMonCliCollector
from .etl_analysis import EtlAnalysisOutcome, skipped_outcome
from .etl_analysis_history import EtlHistoryAnalysisService
from .processes import ProcessCandidate, ProcessDiscoveryError, WindowsProcessProvider
from .reanalysis import ReanalysisResult, ReanalysisService
from .session import (
    SessionError,
    SessionHandle,
    SessionOrchestrator,
    SessionResult,
    default_platform_root,
    default_session_root,
)
from .visualization import (
    ComparisonView,
    FrameTimeView,
    SessionBrowserItem,
    VisualizationError,
    build_comparison_view,
    filter_session_browser,
    build_session_browser,
)


UiState = Literal["selecting", "preparing", "capturing", "analyzing", "results"]

_CAPTURE_FOCUS_SETTLE_MS = 500

_COLORS = {
    "background": "#0b1220",
    "surface": "#111c2f",
    "surface_alt": "#17243a",
    "surface_hover": "#1d2d47",
    "border": "#263957",
    "text": "#edf4ff",
    "muted": "#8da2c0",
    "accent": "#65d6c4",
    "accent_hover": "#8be8d8",
    "accent_text": "#07151a",
    "warning": "#f1c76b",
    "danger": "#ff8c8c",
    "blue": "#82b7ff",
}
_FONT = "Segoe UI"

_ETL_EVIDENCE_LABELS = {
    "cpu_idle_spike": "システムCPU idle増加",
    "disk_io": "ディスクI/O",
    "dpc_isr": "DPC/ISR",
    "flush_io": "Flush I/O",
    "game_cpu_drop": "対象プロセスのCPU低下",
    "hard_fault_burst": "ハードフォルト集中",
    "pagefile_fault": "ページファイルのフォルト",
    "pagefile_read": "ページファイルの読み込み",
    "ready_latency": "スレッドReady遅延",
    "thread_one_lcpu": "1論理CPU相当の占有",
}
_ETL_LIMITATION_LABELS = {
    "candidate_only": "候補であり、原因の確定ではありません",
    "etl_relative_time": "時刻はETL開始基準で、PresentMonとの時刻対応は未確立です",
    "coverage_unverified": "循環ETLの保持範囲を検証できません",
    "loss_unverified": "イベント損失が未検証です",
    "loss_detected": "ETLにイベント損失が記録されています",
    "input_quality_incomplete": "入力データに欠落・空・不完全なファイルがあります",
}
_ETL_REASON_LABELS = {
    "history_cancelled": "履歴選択が変わったため中止しました",
    "history_run_ineligible": "完了済みRunではありません",
    "source_etl_unavailable": "Runに利用可能なETL Artifactがありません",
    "source_etl_ambiguous": "Runに複数のETL Artifactがあり選択できません",
    "source_etl_metadata_missing": "ETLのサイズまたはハッシュ情報がありません",
    "etl_size_limit": "ETLが製品解析のサイズ上限を超えています",
    "extractor_unavailable": "TraceProcessing抽出器を利用できません",
    "extractor_platform_unavailable": "ETL再抽出はWindowsでのみ利用できます",
    "target_identity_unavailable": "Runの対象プロセス名を確認できません",
    "scratch_directory_unavailable": "一時作業領域を利用できません",
    "scratch_space_insufficient": "一時作業領域の空き容量が不足しています",
    "source_etl_integrity_mismatch": "ETL Artifactの整合性を確認できません",
    "extractor_resource_limit": "安全なメモリ余裕がないため抽出を見送りました",
    "extractor_output_limit": "抽出データが製品解析のサイズ上限を超えています",
    "extractor_timeout": "ETL抽出が時間上限に達しました",
    "extractor_failed": "ETLを再抽出できませんでした",
    "history_io_failed": "履歴ETL解析の読み書きに失敗しました",
    "loss_detected": "ETLにイベント損失が記録されています",
    "run_manifest_unavailable": "Run情報を読み込めません",
    "analysis_failed": "ETL分類を作成できませんでした",
    "raw_read_error": "TraceProcessingの出力を読み込めません",
    "analysis_persist_failed": "ETL分類を保存できません",
}


def _etl_analysis_summary(outcome: EtlAnalysisOutcome | None) -> str:
    """Format only bounded, validated ETL-analysis codes for the GUI."""

    if outcome is None:
        return ""
    status_label = {
        "analyzed": "解析済み",
        "reused": "保存済み結果を再利用",
        "skipped": "解析をスキップ",
        "unavailable": "利用不可",
        "resource_rejected": "資源上限により見送り",
        "failed": "解析失敗",
    }.get(outcome.status, "利用不可")
    if outcome.status not in {"analyzed", "reused"}:
        reason = _ETL_REASON_LABELS.get(outcome.reason_code or "", "理由の詳細はありません")
        return f"ETL詳細解析: {status_label}。{reason}。"

    limitations = [
        _ETL_LIMITATION_LABELS[code]
        for code in outcome.limitation_codes
        if code in _ETL_LIMITATION_LABELS
    ]
    coverage = "未検証" if "coverage_unverified" in outcome.limitation_codes else "完全"
    if "loss_detected" in outcome.limitation_codes:
        loss = "損失あり"
    elif "loss_unverified" in outcome.limitation_codes:
        loss = "未検証"
    else:
        loss = "検証済みゼロ"
    lines = [f"ETL詳細解析: {status_label} · coverage {coverage} · loss {loss}"]
    if outcome.source_etl_artifact_id:
        lines.append(f"入力ETL Artifact: {outcome.source_etl_artifact_id}")
    if outcome.candidates:
        confidence_labels = {
            "high": "高",
            "medium": "中",
            "low": "低",
            "unknown": "不明",
        }
        for candidate in outcome.candidates[:5]:
            try:
                start = candidate.start_rel_ns / 1_000_000_000
                stop = candidate.stop_rel_ns / 1_000_000_000
                interval = f"{start:.3f}–{stop:.3f} s"
            except (OverflowError, TypeError, ValueError):
                interval = "時刻不明"
            product_confidence = confidence_labels.get(candidate.product_confidence, "不明")
            if candidate.product_confidence == "unknown":
                product_confidence += "（分類保留）" if candidate.withheld else "（原因未特定）"
            line = (
                f"• {candidate.category} (analyzer {candidate.analyzer_category}), "
                f"{interval}, 製品分類確信度 {product_confidence}、"
                f"解析器出力の確信度 {confidence_labels.get(candidate.analyzer_confidence, '不明')}"
            )
            evidence = [
                _ETL_EVIDENCE_LABELS[code]
                for code in candidate.evidence_codes
                if code in _ETL_EVIDENCE_LABELS
            ][:4]
            if evidence:
                line += "\n  根拠: " + "、".join(evidence)
            if candidate.withheld:
                withheld = ", ".join(
                    f"{item.category} ({_ETL_REASON_LABELS.get(item.reason_code, '条件不足')})"
                    for item in candidate.withheld[:4]
                )
                line += "\n  未提示の分類: " + withheld
            lines.append(line)
    else:
        lines.append("候補はありません。")

    incomplete = [
        item.filename for item in outcome.input_quality
        if item.status != "available"
    ]
    if incomplete:
        lines.append("入力の欠落・空・不完全: " + ", ".join(incomplete[:4]))
    if limitations:
        lines.append("制約: " + "。".join(limitations[:5]) + "。")
    return "\n".join(lines)


def run_gui(session_root: str | Path | None = None) -> int:
    """Run the optional Tkinter desktop UI."""

    try:
        import tkinter as tk
        from tkinter import filedialog
        from tkinter import messagebox
        from tkinter import ttk
    except ImportError as exc:
        raise RuntimeError("Tkinterが利用できないためGUIを起動できません") from exc

    root = tk.Tk()
    PerfLensApp(
        root,
        session_root or default_session_root(),
        tk=tk,
        filedialog=filedialog,
        messagebox=messagebox,
        ttk=ttk,
    )
    root.mainloop()
    return 0


class _WindowsStopHotkey:
    """Register a temporary stop hotkey without touching Tk off-thread.

    ``RegisterHotKey`` delivers a message to this helper thread.  The helper
    only places an event on the application's queue; all Tk operations still
    happen in the main thread.  The hotkey exists only during an active
    capture, so PerfLens does not monitor keyboard input outside that period.
    """

    _MOD_CONTROL = 0x0002
    _MOD_SHIFT = 0x0004
    _MOD_NOREPEAT = 0x4000
    _VK_F12 = 0x7B
    _WM_HOTKEY = 0x0312
    _WM_QUIT = 0x0012
    _HOTKEY_ID = 0x504C

    def __init__(self, callback: Any) -> None:
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._registered = False
        self._user32: Any = None

    @property
    def available(self) -> bool:
        """Return whether the hotkey was registered for the current capture."""

        return self._registered

    def start(self) -> bool:
        """Try to register ``Ctrl+Shift+F12``; return false if unavailable."""

        if os.name != "nt" or self._thread is not None:
            return False
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.RegisterHotKey.argtypes = [
                wintypes.HWND,
                ctypes.c_int,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.RegisterHotKey.restype = wintypes.BOOL
            user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.UnregisterHotKey.restype = wintypes.BOOL
            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.GetMessageW.restype = ctypes.c_int
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            self._user32 = user32
        except (AttributeError, OSError):
            self._user32 = None
            return False

        self._ready.clear()
        self._registered = False
        self._thread = threading.Thread(
            target=self._run,
            name="PerfLensStopHotkey",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=1.0)
        return self._registered

    def stop(self) -> None:
        """Unregister the hotkey and wait briefly for its message thread."""

        thread = self._thread
        if thread is None:
            return
        if self._thread_id is not None and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(
                    self._thread_id,
                    self._WM_QUIT,
                    0,
                    0,
                )
            except (OSError, ctypes.ArgumentError):
                pass
        thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
        self._registered = False

    def _run(self) -> None:
        user32 = self._user32
        if user32 is None:
            self._ready.set()
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentThreadId.argtypes = []
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            self._thread_id = int(kernel32.GetCurrentThreadId())
        except (AttributeError, OSError):
            self._ready.set()
            return

        try:
            user32.PeekMessageW = getattr(user32, "PeekMessageW")
            user32.PeekMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.PeekMessageW.restype = wintypes.BOOL
            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
            self._registered = bool(
                user32.RegisterHotKey(
                    None,
                    self._HOTKEY_ID,
                    self._MOD_CONTROL | self._MOD_SHIFT | self._MOD_NOREPEAT,
                    self._VK_F12,
                )
            )
        except (AttributeError, OSError, ctypes.ArgumentError):
            self._registered = False
        self._ready.set()
        if not self._registered:
            return

        try:
            message = wintypes.MSG()
            while True:
                result = int(user32.GetMessageW(ctypes.byref(message), None, 0, 0))
                if result <= 0:
                    break
                if message.message == self._WM_HOTKEY:
                    self._callback()
        except (OSError, ctypes.ArgumentError):
            pass
        finally:
            try:
                user32.UnregisterHotKey(None, self._HOTKEY_ID)
            except (OSError, ctypes.ArgumentError):
                pass


def _activate_process_window(pid: int) -> bool:
    """Return focus once to a visible top-level window owned by ``pid``.

    This adapter is deliberately best-effort.  Windows foreground-lock rules,
    exclusive fullscreen games, or anti-cheat software may refuse activation.
    No exception is allowed to affect the capture session.
    """

    if os.name != "nt" or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
    except (AttributeError, OSError):
        return False

    found: wintypes.HWND | None = None

    def callback(hwnd: wintypes.HWND, _lparam: wintypes.LPARAM) -> bool:
        nonlocal found
        if not user32.IsWindowVisible(hwnd):
            return True
        process_id = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return True
        if int(process_id.value) == pid:
            found = hwnd
            return False
        return True

    try:
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        callback_function = callback_type(callback)
        if not user32.EnumWindows(callback_function, 0) or found is None:
            return False
        if user32.IsIconic(found):
            user32.ShowWindow(found, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(found))
    except (AttributeError, OSError, ctypes.ArgumentError):
        return False


def _foreground_process_id() -> int | None:
    """Return the current foreground PID when Win32 makes it available."""

    if os.name != "nt":
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        process_id = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return None
        return int(process_id.value) or None
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None


def _is_process_foreground(pid: int) -> bool:
    """Return whether ``pid`` owns the current foreground window."""

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    return _foreground_process_id() == pid


class PerfLensApp:
    """A presentation layer around the platform-independent session core."""

    def __init__(
        self,
        root: Any,
        session_root: str | Path | None,
        *,
        tk: Any,
        filedialog: Any,
        messagebox: Any,
        ttk: Any,
    ) -> None:
        self.root = root
        self._tk = tk
        self._filedialog = filedialog
        self._messagebox = messagebox
        self._ttk = ttk
        self._session_root = Path(session_root or default_session_root()).expanduser()
        self._provider: WindowsProcessProvider | None = None
        self._candidates: dict[str, ProcessCandidate] = {}
        self._all_candidates: tuple[ProcessCandidate, ...] = ()
        self._orchestrator: SessionOrchestrator | None = None
        self._handle: SessionHandle | None = None
        self._last_result: SessionResult | None = None
        self._worker_events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._state: UiState = "selecting"
        self._capture_started_monotonic: float | None = None
        self._capture_clock_after_id: Any = None
        self._capture_start_after_id: Any = None
        self._worker_poll_after_id: Any = None
        self._capture_pid: int | None = None
        self._pending_candidate: ProcessCandidate | None = None
        self._capture_focus_warning: str | None = None
        self._result_output_base_text = ""
        self._save_ai_prompt_button: Any = None
        self._capture_presets: dict[str, CapturePreset] = {
            preset.preset_id: preset for preset in builtin_capture_presets()
        }
        self._capture_preset_display: dict[str, str] = {
            f"{preset.preset_id} — {preset.label}": preset.preset_id
            for preset in self._capture_presets.values()
        }
        self._capture_preset_var: Any = None
        self._history_window: Any = None
        self._history_tree: Any = None
        self._history_items: dict[str, SessionBrowserItem] = {}
        self._history_all_items: tuple[SessionBrowserItem, ...] = ()
        self._history_application_var: Any = None
        self._history_state_var: Any = None
        self._history_started_after_var: Any = None
        self._history_started_before_var: Any = None
        self._history_open_button: Any = None
        self._history_export_button: Any = None
        self._history_ai_prompt_button: Any = None
        self._history_ai_prompt_save_button: Any = None
        self._history_compare_button: Any = None
        self._history_frame_time_canvas: Any = None
        self._history_frame_time_summary: Any = None
        self._history_loading_run_id: str | None = None
        self._history_loading_run_ids: tuple[str, ...] | None = None
        self._history_reanalysis: ReanalysisResult | None = None
        self._history_etl_analysis: EtlAnalysisOutcome | None = None
        self._history_etl_cancel_event: threading.Event | None = None
        self._history_catalog: SQLiteCatalog | None = None
        self._history_catalog_ready = False
        self._history_selected_run_id: str | None = None
        self._history_selected_run_ids: tuple[str, ...] = ()
        self._history_request_token = 0
        self._comparison_window: Any = None
        self._comparison_summary: Any = None
        self._comparison_detail: Any = None
        self._comparison_tree: Any = None
        self._comparison_save_button: Any = None
        self._comparison_view: ComparisonView | None = None
        self._comparison_detail_base_text = ""
        self._stop_hotkey = _WindowsStopHotkey(
            lambda: self._worker_events.put(("stop_hotkey", None))
        )

        root.title("PerfLens  /  PCゲーム性能解析")
        root.geometry("1080x720")
        root.minsize(860, 600)
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.bind("<Escape>", self._on_escape)
        root.bind("<F5>", self._on_refresh_key)
        self._configure_style()
        self._build_widgets()
        self._initialize_provider()
        # Worker threads only enqueue completed results.  All Tk calls stay in
        # this main event-loop callback, including error handling.
        self._worker_poll_after_id = root.after(50, self._poll_worker_events)

    def _configure_style(self) -> None:
        style = self._ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except self._tk.TclError:
            pass
        style.configure(
            ".",
            background=_COLORS["background"],
            foreground=_COLORS["text"],
            font=(_FONT, 10),
        )
        style.configure("App.TFrame", background=_COLORS["background"])
        style.configure("Card.TFrame", background=_COLORS["surface"])
        style.configure("Inset.TFrame", background=_COLORS["surface_alt"])
        style.configure(
            "Brand.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["accent"],
            font=(_FONT, 19, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "PageTitle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["text"],
            font=(_FONT, 22, "bold"),
        )
        style.configure(
            "Body.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 10),
        )
        style.configure(
            "CardTitle.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            font=(_FONT, 11, "bold"),
        )
        style.configure(
            "CardBody.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "InsetBody.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            font=(_FONT, 10),
        )
        style.configure(
            "InsetSubtitle.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "CardValue.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            font=(_FONT, 20, "bold"),
        )
        style.configure(
            "MetricUnit.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "StepActive.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["accent"],
            font=(_FONT, 9, "bold"),
        )
        style.configure(
            "StepDone.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["blue"],
            font=(_FONT, 9),
        )
        style.configure(
            "StepIdle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "Status.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["accent"],
            padding=(10, 5),
            font=(_FONT, 9, "bold"),
        )
        style.configure(
            "Primary.TButton",
            background=_COLORS["accent"],
            foreground=_COLORS["accent_text"],
            borderwidth=0,
            focusthickness=0,
            padding=(18, 10),
            font=(_FONT, 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[
                ("disabled", _COLORS["border"]),
                ("active", _COLORS["accent_hover"]),
            ],
            foreground=[("disabled", _COLORS["muted"])],
        )
        style.configure(
            "Secondary.TButton",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            borderwidth=0,
            focusthickness=0,
            padding=(14, 9),
        )
        style.map(
            "Secondary.TButton",
            background=[
                ("disabled", _COLORS["surface"]),
                ("active", _COLORS["surface_hover"]),
            ],
            foreground=[("disabled", _COLORS["muted"])],
        )
        style.configure(
            "Treeview",
            background=_COLORS["surface"],
            fieldbackground=_COLORS["surface"],
            foreground=_COLORS["text"],
            borderwidth=0,
            rowheight=34,
            font=(_FONT, 9),
        )
        style.configure(
            "Treeview.Heading",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["muted"],
            borderwidth=0,
            relief="flat",
            font=(_FONT, 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#245268")],
            foreground=[("selected", _COLORS["text"])],
        )
        style.configure(
            "Tool.TCheckbutton",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.map(
            "Tool.TCheckbutton",
            background=[("active", _COLORS["background"])],
            foreground=[("active", _COLORS["text"])],
        )
        style.configure(
            "Search.TEntry",
            fieldbackground=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            insertcolor=_COLORS["text"],
            borderwidth=0,
            padding=(8, 5),
        )

    def _build_widgets(self) -> None:
        shell = self._ttk.Frame(self.root, style="App.TFrame", padding=(30, 24, 30, 22))
        shell.pack(fill="both", expand=True)

        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 22))
        brand = self._ttk.Frame(header, style="App.TFrame")
        brand.pack(side="left")
        self._ttk.Label(brand, text="PERFLENS", style="Brand.TLabel").pack(anchor="w")
        self._ttk.Label(
            brand,
            text="PCゲームのフレーム体験を、計測から見える化まで",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(2, 0))
        self._header_status = self._ttk.Label(header, text="READY", style="Status.TLabel")
        self._header_status.pack(side="right", anchor="n")

        self._steps = self._build_stepper(shell)
        self._content = self._ttk.Frame(shell, style="App.TFrame")
        self._content.pack(fill="both", expand=True)

        self._pages: dict[str, Any] = {}
        self._build_selection_page()
        self._build_capture_page()
        self._build_results_page()

        footer = self._ttk.Frame(shell, style="App.TFrame")
        footer.pack(fill="x", pady=(18, 0))
        self._status = self._ttk.Label(footer, text="準備中", style="Subtitle.TLabel")
        self._status.pack(side="left")
        self._ttk.Label(
            footer,
            text="計測中はリアルタイム解析を行いません  ·  F5 更新  ·  Esc 停止",
            style="Subtitle.TLabel",
        ).pack(side="right")
        self._set_state("selecting")

    def _build_stepper(self, parent: Any) -> dict[str, tuple[Any, Any]]:
        stepper = self._ttk.Frame(parent, style="App.TFrame")
        stepper.pack(fill="x", pady=(0, 20))
        labels = (
            ("selecting", "01", "対象を選択"),
            ("capturing", "02", "計測"),
            ("results", "03", "結果を確認"),
        )
        steps: dict[str, tuple[Any, Any]] = {}
        for index, (state, number, title) in enumerate(labels):
            block = self._ttk.Frame(stepper, style="App.TFrame")
            block.pack(side="left", fill="x", expand=True)
            number_label = self._ttk.Label(block, text=number, style="StepIdle.TLabel")
            number_label.pack(side="left")
            title_label = self._ttk.Label(block, text=f"  {title}", style="StepIdle.TLabel")
            title_label.pack(side="left")
            steps[state] = (number_label, title_label)
            if index < len(labels) - 1:
                self._ttk.Label(
                    stepper,
                    text="────",
                    style="StepIdle.TLabel",
                ).pack(side="left", padx=(6, 12))
        return steps

    def _build_selection_page(self) -> None:
        page = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["selecting"] = page

        self._ttk.Label(page, text="計測するゲームを選択", style="PageTitle.TLabel").pack(anchor="w")
        self._ttk.Label(
            page,
            text="起動中のウィンドウから候補を表示します。計測対象を1つ選んでください。",
            style="Body.TLabel",
        ).pack(anchor="w", pady=(5, 18))

        toolbar = self._ttk.Frame(page, style="App.TFrame")
        toolbar.pack(fill="x", pady=(0, 10))
        self._candidate_count = self._ttk.Label(toolbar, text="候補を確認中…", style="Body.TLabel")
        self._candidate_count.pack(side="left")
        self._candidate_filter_var = self._tk.StringVar(value="")
        self._ttk.Entry(
            toolbar,
            textvariable=self._candidate_filter_var,
            width=24,
            style="Search.TEntry",
        ).pack(side="right", padx=(10, 0))
        self._ttk.Label(toolbar, text="検索", style="Body.TLabel").pack(side="right")
        self._candidate_filter_var.trace_add("write", self._on_candidate_filter_changed)
        self._include_low_confidence_var = self._tk.BooleanVar(value=True)
        self._ttk.Checkbutton(
            toolbar,
            text="低信頼候補も表示（全画面ゲーム向け）",
            variable=self._include_low_confidence_var,
            command=self._refresh,
            style="Tool.TCheckbutton",
        ).pack(side="right", padx=(0, 14))
        self._refresh_button = self._ttk.Button(
            toolbar,
            text="↻  候補を更新",
            command=self._refresh,
            style="Secondary.TButton",
        )
        self._refresh_button.pack(side="right")
        self._history_button = self._ttk.Button(
            toolbar,
            text="保存済み計測を見る",
            command=self._open_history_browser,
            style="Secondary.TButton",
        )
        self._history_button.pack(side="right", padx=(8, 0))

        table_card = self._ttk.Frame(page, style="Card.TFrame", padding=10)
        table_card.pack(fill="both", expand=True)
        columns = ("name", "pid", "window", "score", "reasons")
        self._tree = self._ttk.Treeview(
            table_card,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        headings = {
            "name": "プロセス",
            "pid": "PID",
            "window": "ウィンドウ",
            "score": "信号",
            "reasons": "候補理由",
        }
        widths = {"name": 190, "pid": 75, "window": 270, "score": 70, "reasons": 330}
        for column in columns:
            self._tree.heading(column, text=headings[column])
            self._tree.column(column, width=widths[column], anchor="w", stretch=column != "pid")
        self._tree.bind("<<TreeviewSelect>>", self._on_candidate_selected)
        scrollbar = self._ttk.Scrollbar(table_card, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        selection_card = self._ttk.Frame(page, style="Inset.TFrame", padding=(14, 11))
        selection_card.pack(fill="x", pady=(12, 0))
        self._selected_game = self._ttk.Label(
            selection_card,
            text="候補を選択すると、ここに対象プロセスが表示されます",
            style="InsetBody.TLabel",
        )
        self._selected_game.pack(side="left", fill="x", expand=True)
        preset_box = self._ttk.Frame(selection_card, style="Inset.TFrame")
        preset_box.pack(side="right", padx=(12, 10))
        self._ttk.Label(preset_box, text="計測設定", style="InsetSubtitle.TLabel").pack(side="left", padx=(0, 6))
        preset_values = tuple(self._capture_preset_display)
        self._capture_preset_var = self._tk.StringVar(value=preset_values[0])
        self._ttk.Combobox(
            preset_box,
            textvariable=self._capture_preset_var,
            values=preset_values,
            state="readonly",
            width=19,
        ).pack(side="left")
        self._start_button = self._ttk.Button(
            selection_card,
            text="計測を開始  →",
            command=self._start,
            style="Primary.TButton",
            state="disabled",
        )
        self._start_button.pack(side="right")

        self._ttk.Label(
            page,
            text="候補スコアはウィンドウや実行ファイルなどの信号による順位です。低信頼候補は全画面ゲームや権限制限で情報が少ない場合に表示されます。ゲームであることを保証するものではありません。",
            style="Subtitle.TLabel",
            wraplength=900,
        ).pack(anchor="w", pady=(10, 0))

    def _build_capture_page(self) -> None:
        page = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["capturing"] = page

        self._ttk.Label(page, text="ゲームを操作してください", style="PageTitle.TLabel").pack(anchor="w")
        self._ttk.Label(
            page,
            text="計測中はPerfLensを最小化し、ゲームのフォーカスを維持します。",
            style="Body.TLabel",
        ).pack(anchor="w", pady=(5, 18))

        card = self._ttk.Frame(page, style="Card.TFrame", padding=(28, 26))
        card.pack(fill="both", expand=True)
        self._capture_process = self._ttk.Label(card, text="", style="CardTitle.TLabel")
        self._capture_process.pack(anchor="w")
        self._capture_state = self._ttk.Label(card, text="計測中", style="CardValue.TLabel")
        self._capture_state.pack(anchor="w", pady=(30, 4))
        self._capture_elapsed = self._ttk.Label(card, text="経過時間  00:00", style="CardBody.TLabel")
        self._capture_elapsed.pack(anchor="w")
        self._capture_message = self._ttk.Label(
            card,
            text="ゲームの操作を続け、再現したい場面を十分に記録してください。",
            style="CardBody.TLabel",
            wraplength=760,
        )
        self._capture_message.pack(anchor="w", pady=(28, 0))

        shortcut = self._ttk.Frame(card, style="Inset.TFrame", padding=(14, 12))
        shortcut.pack(fill="x", pady=(28, 0))
        self._capture_shortcut = self._ttk.Label(
            shortcut,
            text="停止: Ctrl + Shift + F12  （ゲームにフォーカスしたまま）",
            style="InsetBody.TLabel",
        )
        self._capture_shortcut.pack(anchor="w")
        self._ttk.Label(
            shortcut,
            text="ショートカットが使えない場合は、タスクバーからPerfLensを戻して停止ボタンを押してください。",
            style="InsetSubtitle.TLabel",
            wraplength=760,
        ).pack(anchor="w", pady=(5, 0))

        actions = self._ttk.Frame(page, style="App.TFrame")
        actions.pack(fill="x", pady=(14, 0))
        self._stop_button = self._ttk.Button(
            actions,
            text="計測終了・解析  →",
            command=self._stop,
            style="Primary.TButton",
        )
        self._stop_button.pack(side="right")

    def _build_results_page(self) -> None:
        page = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["results"] = page

        self._ttk.Label(page, text="計測結果", style="PageTitle.TLabel").pack(anchor="w")
        self._ttk.Label(
            page,
            text="計測データから、見えている傾向と追加確認の手がかりを整理しました。",
            style="Body.TLabel",
        ).pack(anchor="w", pady=(5, 16))

        verdict = self._ttk.Frame(page, style="Card.TFrame", padding=(18, 15))
        verdict.pack(fill="x")
        verdict_left = self._ttk.Frame(verdict, style="Card.TFrame")
        verdict_left.pack(side="left", fill="x", expand=True)
        self._result_diagnosis = self._ttk.Label(verdict_left, text="--", style="CardTitle.TLabel")
        self._result_diagnosis.pack(anchor="w")
        self._result_summary = self._ttk.Label(
            verdict_left,
            text="",
            style="CardBody.TLabel",
            wraplength=760,
        )
        self._result_summary.pack(anchor="w", pady=(5, 0))
        self._result_confidence = self._ttk.Label(verdict, text="", style="Status.TLabel")
        self._result_confidence.pack(side="right", anchor="n")

        metrics = self._ttk.Frame(page, style="App.TFrame")
        metrics.pack(fill="x", pady=(12, 0))
        self._result_metric_vars: dict[str, Any] = {}
        self._metric_card(metrics, "平均FPS", "fps", "FPS")
        self._metric_card(metrics, "1% Low", "one_percent_low", "FPS")
        self._metric_card(metrics, "フレームタイム p95", "p95", "ms")
        self._metric_card(metrics, "スタッター候補", "stutters", "件")

        chart = self._ttk.Frame(page, style="Card.TFrame", padding=(14, 12))
        chart.pack(fill="x", pady=(12, 0))
        chart_header = self._ttk.Frame(chart, style="Card.TFrame")
        chart_header.pack(fill="x")
        self._ttk.Label(chart_header, text="フレームタイム推移", style="CardTitle.TLabel").pack(side="left")
        self._frame_time_summary = self._ttk.Label(
            chart_header,
            text="計測終了後に保存済みデータから表示します",
            style="InsetSubtitle.TLabel",
        )
        self._frame_time_summary.pack(side="right")
        self._frame_time_canvas = self._tk.Canvas(
            chart,
            height=156,
            background=_COLORS["surface"],
            highlightthickness=0,
            borderwidth=0,
        )
        self._frame_time_canvas.pack(fill="x", pady=(10, 0))

        details = self._ttk.Frame(page, style="Card.TFrame", padding=(14, 12))
        details.pack(fill="both", expand=True, pady=(12, 0))
        self._ttk.Label(details, text="根拠と注意点", style="CardTitle.TLabel").pack(anchor="w")
        self._result_detail = self._tk.Text(
            details,
            height=6,
            state="disabled",
            wrap="word",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            insertbackground=_COLORS["text"],
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            font=(_FONT, 9),
            padx=2,
            pady=8,
        )
        self._result_detail.pack(fill="both", expand=True)

        output = self._ttk.Frame(page, style="Inset.TFrame", padding=(12, 10))
        output.pack(fill="x", pady=(12, 0))
        self._result_output = self._ttk.Label(
            output,
            text="",
            style="InsetSubtitle.TLabel",
            wraplength=720,
        )
        self._result_output.pack(side="left", fill="x", expand=True)
        output_actions = self._ttk.Frame(output, style="Inset.TFrame")
        output_actions.pack(side="right")
        self._copy_prompt_button = self._ttk.Button(
            output_actions,
            text="AI分析文をコピー",
            command=self._copy_ai_prompt,
            style="Secondary.TButton",
        )
        self._copy_prompt_button.pack(side="left", padx=(8, 0))
        self._save_ai_prompt_button = self._ttk.Button(
            output_actions,
            text="AI分析文を保存",
            command=self._save_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_ai_prompt_button.pack(side="left", padx=(8, 0))
        self._save_summary_button = self._ttk.Button(
            output_actions,
            text="概要JSONを保存",
            command=self._save_summary_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_summary_button.pack(side="left", padx=(8, 0))
        self._open_folder_button = self._ttk.Button(
            output_actions,
            text="フォルダーを開く",
            command=self._open_session_folder,
            style="Secondary.TButton",
        )
        self._open_folder_button.pack(side="left", padx=(8, 0))

        actions = self._ttk.Frame(page, style="App.TFrame")
        actions.pack(fill="x", pady=(14, 0))
        self._new_capture_button = self._ttk.Button(
            actions,
            text="← 新しい計測",
            command=self._new_capture,
            style="Primary.TButton",
        )
        self._new_capture_button.pack(side="right")

    def _metric_card(self, parent: Any, title: str, key: str, unit: str) -> None:
        card = self._ttk.Frame(parent, style="Card.TFrame", padding=(14, 11))
        card.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._ttk.Label(card, text=title, style="CardBody.TLabel").pack(anchor="w")
        value = self._ttk.Label(card, text="--", style="CardValue.TLabel")
        value.pack(anchor="w", pady=(3, 0))
        self._ttk.Label(card, text=unit, style="MetricUnit.TLabel").pack(anchor="w")
        self._result_metric_vars[key] = value

    def _initialize_provider(self) -> None:
        try:
            self._provider = WindowsProcessProvider()
        except ProcessDiscoveryError as exc:
            self._set_status(str(exc))
            self._show_selection_error("Windows上で起動してください。\n" + str(exc))
            self._refresh_button.configure(state="disabled")
            self._start_button.configure(state="disabled")
            return
        self._refresh()

    def _refresh(self) -> None:
        if self._provider is None or self._handle is not None or self._state != "selecting":
            return
        try:
            candidates = self._provider.list_candidates(
                include_low_confidence=bool(self._include_low_confidence_var.get())
            )
        except ProcessDiscoveryError as exc:
            self._set_status(str(exc))
            self._show_selection_error(str(exc))
            return
        self._all_candidates = tuple(
            candidate
            for candidate in candidates
            if not any(
                reason in {"system process", "PerfLens process", "PresentMon process"}
                for reason in candidate.reasons
            )
            and candidate.score >= 0
        )
        self._apply_candidate_filter()
        candidates = self._all_candidates
        if not candidates:
            self._show_selection_error(
                "候補が見つかりません。ゲームを起動してから「候補を更新」を押してください。"
            )
        else:
            self._show_result("")
            self._selected_game.configure(
                text="候補を選択すると、ここに対象プロセスが表示されます",
                foreground=_COLORS["muted"],
            )
            self._start_button.configure(state="disabled")
        self._set_status(f"候補を更新しました  ·  {len(candidates)}件")

    def _on_candidate_filter_changed(self, *_args: Any) -> None:
        if self._state == "selecting":
            self._apply_candidate_filter()

    def _apply_candidate_filter(self) -> None:
        """Render the cached process list without re-enumerating Windows."""

        query = self._candidate_filter_var.get().strip().casefold()
        candidates = tuple(
            candidate
            for candidate in self._all_candidates
            if not query
            or query in candidate.identity.name.casefold()
            or query in (candidate.window_title or "").casefold()
        )
        for item in self._tree.get_children():
            self._tree.delete(item)
        self._candidates.clear()
        self._tree.tag_configure("low-confidence", foreground=_COLORS["warning"])
        for index, candidate in enumerate(candidates):
            item_id = f"candidate-{index}"
            identity = candidate.identity
            tags = ("low-confidence",) if candidate.score < 50 else ()
            self._tree.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    identity.name,
                    identity.pid,
                    candidate.window_title or "-",
                    candidate.score,
                    ", ".join(candidate.reasons),
                ),
                tags=tags,
            )
            self._candidates[item_id] = candidate
        if query:
            self._candidate_count.configure(
                text=f"検索結果  {len(candidates)} / {len(self._all_candidates)}件"
            )
        else:
            self._candidate_count.configure(text=f"計測候補  {len(candidates)}件")
        self._start_button.configure(state="disabled")

    def _on_candidate_selected(self, _event: Any = None) -> None:
        selection = self._tree.selection()
        candidate = self._candidates.get(selection[0]) if selection else None
        if candidate is None:
            self._start_button.configure(state="disabled")
            return
        identity = candidate.identity
        window = candidate.window_title or "ウィンドウ情報なし"
        self._selected_game.configure(
            text=f"選択中  {identity.name}  ·  PID {identity.pid}  ·  {window}",
            foreground=_COLORS["text"],
        )
        self._start_button.configure(state="normal")

    def _start(self) -> None:
        selection = self._tree.selection()
        candidate = self._candidates.get(selection[0]) if selection else None
        if candidate is None:
            self._messagebox.showinfo("PerfLens", "計測するゲーム候補を選択してください")
            return
        if self._provider is None:
            return
        selected_display = self._capture_preset_var.get() if self._capture_preset_var is not None else ""
        preset_id = self._capture_preset_display.get(selected_display, "")
        preset = self._capture_presets.get(preset_id)
        if preset is None:
            self._messagebox.showerror("計測を開始できません", "計測設定が不正です")
            return
        if self._history_window is not None:
            self._close_history_browser()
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
            self._orchestrator = SessionOrchestrator(
                self._session_root,
                self._provider,
                collector,
                platform_store=platform_store,
                capture_preset=preset,
            )
        except (ArtifactStoreError, BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._orchestrator = None
            self._handle = None
            self._messagebox.showerror("計測を開始できません", str(exc))
            self._set_status("準備完了")
            return

        self._capture_pid = candidate.identity.pid
        self._pending_candidate = candidate
        self._capture_focus_warning = None
        self._capture_started_monotonic = None
        self._refresh_button.configure(state="disabled")
        self._start_button.configure(state="disabled")
        self._capture_process.configure(
            text=f"{candidate.identity.name}  ·  PID {candidate.identity.pid}",
        )
        self._capture_state.configure(text="計測準備中")
        self._capture_message.configure(
            text="PerfLensを隠してゲームへフォーカスを戻しています。安定後に計測を開始します。"
        )
        self._stop_button.configure(state="disabled")
        self._set_state("preparing")
        self._set_status("ゲームへフォーカスを戻しています…")
        if not self._stop_hotkey.start():
            self._capture_focus_warning = (
                "停止用グローバルホットキーを登録できませんでした。"
                "停止時にGUIへ戻すとフォーカス遷移の影響が残る可能性があります。"
            )
            self._capture_shortcut.configure(
                text="停止: タスクバーからPerfLensを戻して停止ボタンを押してください。"
            )
        else:
            self._capture_shortcut.configure(
                text="停止: Ctrl + Shift + F12  （ゲームにフォーカスしたまま）"
            )

        # Activate the game while PerfLens is still the foreground process so
        # Windows foreground-lock rules are most likely to allow it. Minimize
        # PerfLens afterwards, leaving a taskbar fallback if the global key is
        # unavailable, and keep the UI transition outside the capture window.
        if not _activate_process_window(candidate.identity.pid):
            focus_warning = (
                "ゲームウィンドウのフォーカスを確認できませんでした。"
                "計測開始後もゲームにフォーカスがあることを確認してください。"
            )
            self._capture_focus_warning = (
                f"{self._capture_focus_warning} {focus_warning}"
                if self._capture_focus_warning
                else focus_warning
            )
        try:
            self.root.iconify()
        except self._tk.TclError as exc:
            self._finish_failed(RuntimeError(f"PerfLensを最小化できません: {exc}"))
            return
        self._capture_start_after_id = self.root.after(
            _CAPTURE_FOCUS_SETTLE_MS,
            self._start_capture_after_focus,
        )

    def _start_capture_after_focus(self) -> None:
        """Start PresentMon only after the game has had time to regain focus."""

        self._capture_start_after_id = None
        if self._state != "preparing" or self._orchestrator is None:
            return
        candidate = self._pending_candidate
        if candidate is None:
            self._finish_failed(RuntimeError("計測対象が準備状態から失われました"))
            return
        if not _is_process_foreground(candidate.identity.pid):
            focus_warning = (
                "計測開始直前にゲームのフォーカスを確認できませんでした。"
                "この結果はフォーカス遷移の影響を含む可能性があります。"
            )
            self._capture_focus_warning = (
                f"{self._capture_focus_warning} {focus_warning}"
                if self._capture_focus_warning
                else focus_warning
            )
        try:
            self._handle = self._orchestrator.start_candidate(candidate)
        except (BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._finish_failed(exc)
            return

        self._capture_started_monotonic = monotonic()
        self._capture_state.configure(text="計測中")
        self._capture_message.configure(
            text="ゲームの操作を続け、再現したい場面を十分に記録してください。"
        )
        self._stop_button.configure(state="normal")
        self._set_state("capturing")
        self._set_status(f"計測中  ·  {candidate.identity.name}")
        self._schedule_capture_clock()

    def _schedule_capture_clock(self) -> None:
        if self._state != "capturing" or self._capture_started_monotonic is None:
            return
        elapsed = max(0, int(monotonic() - self._capture_started_monotonic))
        minutes, seconds = divmod(elapsed, 60)
        hours, minutes = divmod(minutes, 60)
        value = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
        self._capture_elapsed.configure(text=f"経過時間  {value}")
        self._capture_clock_after_id = self.root.after(1000, self._schedule_capture_clock)

    def _stop(self) -> None:
        orchestrator = self._orchestrator
        handle = self._handle
        if orchestrator is None or handle is None or self._state != "capturing":
            return
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._stop_button.configure(state="disabled")
        self._capture_state.configure(text="停止して解析中…")
        self._capture_message.configure(
            text="PresentMonを停止し、CSVの読み込みと解析を行っています。しばらくお待ちください。"
        )
        self._set_state("analyzing")
        self._set_status("PresentMonを停止し、CSVを解析しています…")
        worker = threading.Thread(
            target=self._finish_capture,
            args=(orchestrator, handle),
            name="PerfLensAnalysis",
            daemon=True,
        )
        worker.start()

    def _finish_capture(self, orchestrator: SessionOrchestrator, handle: SessionHandle) -> None:
        try:
            result = orchestrator.stop(handle)
        except Exception as exc:
            self._worker_events.put(("failed", exc))
        else:
            self._worker_events.put(("succeeded", result))

    def _poll_worker_events(self) -> None:
        """Deliver worker results from Tk's event loop thread."""

        while True:
            try:
                event, value = self._worker_events.get_nowait()
            except queue.Empty:
                break
            if event == "stop_hotkey":
                if self._state == "capturing":
                    self._stop()
                elif self._state == "preparing":
                    self._cancel_preparing_capture()
            elif event == "succeeded" and isinstance(value, SessionResult):
                self._finish_succeeded(value)
            elif event == "history_succeeded" and isinstance(value, tuple) and len(value) in {3, 4, 5}:
                run_id, token, view = value[:3]
                reanalysis = value[3] if len(value) >= 4 else None
                etl_analysis = value[4] if len(value) == 5 else None
                if (
                    isinstance(run_id, str)
                    and isinstance(token, int)
                    and isinstance(view, FrameTimeView)
                    and (reanalysis is None or isinstance(reanalysis, ReanalysisResult))
                    and (etl_analysis is None or isinstance(etl_analysis, EtlAnalysisOutcome))
                ):
                    if token == self._history_request_token:
                        self._history_etl_cancel_event = None
                    self._finish_history_succeeded(run_id, token, view, reanalysis, etl_analysis)
                else:
                    self._finish_history_failed(
                        run_id if isinstance(run_id, str) else "",
                        token if isinstance(token, int) else -1,
                        RuntimeError("履歴workerの結果が不正です"),
                    )
            elif event == "history_failed" and isinstance(value, tuple) and len(value) == 3:
                run_id, token, error = value
                self._finish_history_failed(
                    run_id if isinstance(run_id, str) else "",
                    token if isinstance(token, int) else -1,
                    error if isinstance(error, BaseException) else RuntimeError("履歴workerのエラーが不正です"),
                )
            elif event == "history_comparison_succeeded" and isinstance(value, tuple) and len(value) == 3:
                run_ids, token, view = value
                if (
                    isinstance(run_ids, tuple)
                    and len(run_ids) == 2
                    and all(isinstance(run_id, str) for run_id in run_ids)
                    and isinstance(token, int)
                    and isinstance(view, ComparisonView)
                ):
                    self._finish_history_comparison_succeeded(run_ids, token, view)
                else:
                    self._finish_history_comparison_failed(
                        run_ids if isinstance(run_ids, tuple) else (),
                        token if isinstance(token, int) else -1,
                        RuntimeError("比較workerの結果が不正です"),
                    )
            elif event == "history_comparison_failed" and isinstance(value, tuple) and len(value) == 3:
                run_ids, token, error = value
                self._finish_history_comparison_failed(
                    run_ids if isinstance(run_ids, tuple) else (),
                    token if isinstance(token, int) else -1,
                    error if isinstance(error, BaseException) else RuntimeError("比較workerのエラーが不正です"),
                )
            elif event == "failed" and isinstance(value, BaseException):
                self._finish_failed(value)
            else:
                self._finish_failed(RuntimeError("GUI worker returned an invalid result"))
        try:
            self._worker_poll_after_id = self.root.after(50, self._poll_worker_events)
        except self._tk.TclError:
            self._worker_poll_after_id = None

    def _finish_succeeded(self, result: SessionResult) -> None:
        self._restore_window()
        self._last_result = result
        self._register_history_manifest(result.platform_manifest)
        summary = result.analysis.summary
        evidence = "\n".join(f"• {item.message}" for item in result.diagnostic.evidence[:5])
        limitations = "\n".join(f"• {item}" for item in result.diagnostic.limitations[:4])
        detail = evidence or "利用可能な診断根拠はありません。"
        if limitations:
            detail += f"\n\n注意点:\n{limitations}"
        if result.etw_correlation is not None:
            detail += f"\n\nETW停止後相関: {result.etw_correlation.status}"
            for event in result.etw_correlation.candidates[:5]:
                detail += (
                    f"\n• candidate #{event.sequence}: {event.frame_time_ms:.1f} ms, "
                    f"確信度 {event.confidence}"
                )
                detail += "\n  " + (
                    "; ".join(event.supporting_evidence)
                    if event.supporting_evidence else "相関windowに根拠なし"
                )
            if result.etw_correlation.limitations:
                detail += "\n制約: " + "; ".join(result.etw_correlation.limitations[:2])
        etl_detail = _etl_analysis_summary(result.etl_analysis)
        if etl_detail:
            detail += "\n\n" + etl_detail
        self._set_text(self._result_detail, detail)
        self._result_diagnosis.configure(text=result.diagnostic.title)
        self._result_summary.configure(text=result.diagnostic.summary)
        self._result_confidence.configure(text=f"確信度  {result.diagnostic.confidence}")
        self._result_metric_vars["fps"].configure(text=f"{summary.average_fps:.1f}")
        self._result_metric_vars["one_percent_low"].configure(text=f"{summary.one_percent_low_fps:.1f}")
        self._result_metric_vars["p95"].configure(text=f"{summary.frame_time_p95_ms:.1f}")
        self._result_metric_vars["stutters"].configure(text=str(len(result.analysis.stutter_candidates)))
        self._draw_frame_time_view(result.frame_time_view)
        warnings = list(result.warnings)
        if self._capture_focus_warning:
            warnings.append(self._capture_focus_warning)
        warning_text = ""
        if warnings:
            warning_text = "\n警告: " + " / ".join(warnings)
        self._result_output_base_text = (
            f"AI詳細分析文  {result.paths.ai_prompt_path}"
            f"\nCSV  {result.paths.capture_path}"
            f"{warning_text}"
        )
        self._result_output.configure(text=self._result_output_base_text)
        self._save_summary_button.configure(
            state="normal" if result.platform_reanalysis is not None else "disabled"
        )
        if self._save_ai_prompt_button is not None:
            self._save_ai_prompt_button.configure(state="normal")
        self._set_state("results")
        self._set_status("解析完了")
        self._handle = None
        self._orchestrator = None
        self._capture_pid = None
        self._pending_candidate = None
        self._capture_focus_warning = None
        self._refresh_button.configure(state="normal")

    def _draw_frame_time_view(self, view: FrameTimeView | None) -> None:
        """Render a bounded post-capture view; never run this during capture."""

        self._draw_frame_time_canvas(self._frame_time_canvas, self._frame_time_summary, view)

    def _draw_frame_time_canvas(self, canvas: Any, summary_label: Any, view: FrameTimeView | None) -> None:
        """Render one immutable view into a supplied, already-created Canvas."""

        canvas.delete("all")
        if view is None or not view.points:
            summary_label.configure(text="保存済みの可視化データがありません")
            canvas.create_text(
                18,
                78,
                anchor="w",
                text="フレームタイムのread modelを表示できませんでした。基本統計は利用できます。",
                fill=_COLORS["muted"],
                font=(_FONT, 9),
            )
            return

        width = max(int(canvas.winfo_width()), 760)
        height = max(int(canvas.winfo_height()), 156)
        left, top, right, bottom = 44, 14, 16, 26
        plot_width = max(width - left - right, 1)
        plot_height = max(height - top - bottom, 1)
        values = tuple(point.frame_time_ms for point in view.points)
        minimum = min(values)
        maximum = max(values)
        if math.isclose(minimum, maximum):
            minimum = max(0.0, minimum - 1.0)
            maximum += 1.0
        else:
            padding = (maximum - minimum) * 0.08
            minimum = max(0.0, minimum - padding)
            maximum += padding

        def point_xy(index: int, value: float) -> tuple[float, float]:
            x = left + (plot_width * index / max(len(view.points) - 1, 1))
            ratio = (value - minimum) / max(maximum - minimum, 1e-9)
            return x, top + plot_height * (1.0 - ratio)

        for ratio in (0.0, 0.5, 1.0):
            y = top + plot_height * ratio
            canvas.create_line(left, y, width - right, y, fill=_COLORS["border"], width=1)
        canvas.create_text(
            left - 8,
            top,
            anchor="e",
            text=f"{maximum:.1f}",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )
        canvas.create_text(
            left - 8,
            top + plot_height,
            anchor="e",
            text=f"{minimum:.1f}",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )
        coordinates = [coordinate for index, point in enumerate(view.points) for coordinate in point_xy(index, point.frame_time_ms)]
        if len(coordinates) >= 4:
            canvas.create_line(*coordinates, fill=_COLORS["accent"], width=2, smooth=False)
        for index, point in enumerate(view.points):
            if not point.stutter_candidate:
                continue
            x, y = point_xy(index, point.frame_time_ms)
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=_COLORS["danger"], outline="")
        if view.frame_time_p95_ms is not None:
            p95_y = point_xy(0, min(maximum, max(minimum, view.frame_time_p95_ms)))[1]
            canvas.create_line(
                left,
                p95_y,
                width - right,
                p95_y,
                fill=_COLORS["warning"],
                dash=(4, 3),
                width=1,
            )
        summary_label.configure(
            text=f"{view.total_samples:,} samples  /  p95 {view.frame_time_p95_ms:.1f} ms"
            if view.frame_time_p95_ms is not None
            else f"{view.total_samples:,} samples"
        )

    def _finish_failed(self, error: BaseException) -> None:
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._restore_window()
        self._set_state("selecting")
        self._set_status("計測または解析に失敗しました")
        self._show_selection_error(str(error))
        self._handle = None
        self._orchestrator = None
        self._capture_pid = None
        self._pending_candidate = None
        self._capture_focus_warning = None
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="disabled")
        if self._save_summary_button is not None:
            self._save_summary_button.configure(state="disabled")
        if self._save_ai_prompt_button is not None:
            self._save_ai_prompt_button.configure(state="disabled")

    def _new_capture(self) -> None:
        self._last_result = None
        if self._save_summary_button is not None:
            self._save_summary_button.configure(state="disabled")
        if self._save_ai_prompt_button is not None:
            self._save_ai_prompt_button.configure(state="disabled")
        self._set_state("selecting")
        self._set_status("次の計測対象を選択してください")
        self._refresh()

    def _open_history_browser(self) -> None:
        """Show manifest-backed history without opening Raw or CSV data."""

        if self._state != "selecting":
            return
        if self._history_window is not None:
            try:
                self._history_window.deiconify()
                self._history_window.lift()
            except self._tk.TclError:
                self._history_window = None
            else:
                self._refresh_history_browser()
                return

        window = self._tk.Toplevel(self.root)
        window.title("保存済みの計測  /  PerfLens")
        window.geometry("820x620")
        window.minsize(680, 500)
        window.transient(self.root)
        self._history_window = window

        shell = self._ttk.Frame(window, style="App.TFrame", padding=(18, 16))
        shell.pack(fill="both", expand=True)
        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 10))
        self._ttk.Label(header, text="保存済みの計測", style="PageTitle.TLabel").pack(side="left")
        self._ttk.Button(
            header,
            text="↻ 更新",
            command=self._refresh_history_browser,
            style="Secondary.TButton",
        ).pack(side="right")
        self._history_open_button = self._ttk.Button(
            header,
            text="再解析して表示",
            command=self._open_selected_history,
            style="Primary.TButton",
            state="disabled",
        )
        self._history_open_button.pack(side="right", padx=(0, 8))
        self._history_export_button = self._ttk.Button(
            header,
            text="Run JSONを保存",
            command=self._save_history_run_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_export_button.pack(side="right", padx=(0, 8))
        self._history_ai_prompt_button = self._ttk.Button(
            header,
            text="AI分析文をコピー",
            command=self._copy_history_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_ai_prompt_button.pack(side="right", padx=(0, 8))
        self._history_ai_prompt_save_button = self._ttk.Button(
            header,
            text="AI分析文を保存",
            command=self._save_history_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_ai_prompt_save_button.pack(side="right", padx=(0, 8))
        self._history_compare_button = self._ttk.Button(
            header,
            text="2件を比較",
            command=self._compare_selected_history,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_compare_button.pack(side="right", padx=(0, 8))
        self._history_status = self._ttk.Label(
            shell,
            text="Run manifestから読み込みます。CSVは開きません。",
            style="Body.TLabel",
        )
        self._history_status.pack(anchor="w", pady=(0, 10))

        filters = self._ttk.Frame(shell, style="App.TFrame")
        filters.pack(fill="x", pady=(0, 10))
        self._history_application_var = self._tk.StringVar(value="")
        self._ttk.Label(filters, text="アプリ", style="Body.TLabel").pack(side="left")
        self._ttk.Entry(
            filters,
            textvariable=self._history_application_var,
            width=16,
            style="Search.TEntry",
        ).pack(side="left", padx=(5, 12))
        self._history_state_var = self._tk.StringVar(value="すべて")
        self._ttk.Label(filters, text="状態", style="Body.TLabel").pack(side="left")
        self._ttk.Combobox(
            filters,
            textvariable=self._history_state_var,
            values=("すべて", "planned", "collecting", "collected", "normalized", "analyzed", "failed"),
            state="readonly",
            width=13,
        ).pack(side="left", padx=(5, 12))
        self._history_started_after_var = self._tk.StringVar(value="")
        self._ttk.Label(filters, text="開始日", style="Body.TLabel").pack(side="left")
        self._ttk.Entry(
            filters,
            textvariable=self._history_started_after_var,
            width=11,
            style="Search.TEntry",
        ).pack(side="left", padx=(5, 4))
        self._ttk.Label(filters, text="〜", style="Body.TLabel").pack(side="left")
        self._history_started_before_var = self._tk.StringVar(value="")
        self._ttk.Entry(
            filters,
            textvariable=self._history_started_before_var,
            width=11,
            style="Search.TEntry",
        ).pack(side="left", padx=(4, 12))
        self._ttk.Button(
            filters,
            text="適用",
            command=self._apply_history_filters,
            style="Secondary.TButton",
        ).pack(side="right")
        self._ttk.Button(
            filters,
            text="クリア",
            command=self._clear_history_filters,
            style="Secondary.TButton",
        ).pack(side="right", padx=(0, 6))

        card = self._ttk.Frame(shell, style="Card.TFrame", padding=8)
        card.pack(fill="both", expand=True)
        columns = ("application", "state", "started", "artifacts", "run_id")
        tree = self._ttk.Treeview(card, columns=columns, show="headings", selectmode="extended")
        headings = {
            "application": "アプリケーション",
            "state": "状態",
            "started": "開始時刻",
            "artifacts": "Artifact",
            "run_id": "Run ID",
        }
        widths = {"application": 190, "state": 92, "started": 165, "artifacts": 72, "run_id": 245}
        for column in columns:
            tree.heading(column, text=headings[column])
            tree.column(column, width=widths[column], anchor="w", stretch=column in {"application", "run_id"})
        tree.bind("<<TreeviewSelect>>", self._on_history_selected)
        scrollbar = self._ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._history_tree = tree

        self._history_detail = self._ttk.Label(
            shell,
            text="一覧から計測を選ぶと、Runの保存状態を表示します。",
            style="InsetBody.TLabel",
            wraplength=760,
        )
        self._history_detail.pack(fill="x", pady=(10, 0), padx=2)
        chart_header = self._ttk.Frame(shell, style="App.TFrame")
        chart_header.pack(fill="x", pady=(12, 0))
        self._ttk.Label(chart_header, text="フレームタイム推移", style="Body.TLabel").pack(side="left")
        self._history_frame_time_summary = self._ttk.Label(
            chart_header,
            text="履歴を選んで再解析してください",
            style="Subtitle.TLabel",
        )
        self._history_frame_time_summary.pack(side="right")
        self._history_frame_time_canvas = self._tk.Canvas(
            shell,
            height=156,
            background=_COLORS["surface"],
            highlightthickness=0,
            borderwidth=0,
        )
        self._history_frame_time_canvas.pack(fill="x", pady=(7, 0))
        window.protocol("WM_DELETE_WINDOW", self._close_history_browser)
        self._refresh_history_browser()

    def _open_comparison_window(self, baseline_run_id: str, target_run_id: str) -> None:
        """Create the comparison renderer without exposing Raw artifacts."""

        if self._comparison_window is not None:
            self._close_comparison_window()
        window = self._tk.Toplevel(self.root)
        window.title("Run比較  /  PerfLens")
        window.geometry("900x600")
        window.minsize(720, 460)
        window.transient(self.root)
        self._comparison_window = window

        shell = self._ttk.Frame(window, style="App.TFrame", padding=(18, 16))
        shell.pack(fill="both", expand=True)
        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 8))
        self._ttk.Label(header, text="Runを比較", style="PageTitle.TLabel").pack(side="left")
        self._comparison_summary = self._ttk.Label(
            header,
            text="比較を準備しています…",
            style="Status.TLabel",
        )
        self._comparison_summary.pack(side="right")
        self._comparison_save_button = self._ttk.Button(
            header,
            text="比較JSONを保存",
            command=self._save_comparison_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._comparison_save_button.pack(side="right", padx=(0, 10))
        self._comparison_detail = self._ttk.Label(
            shell,
            text=(
                f"Baseline: {baseline_run_id}\n"
                f"Target: {target_run_id}\n"
                "Raw Runをworkerで再解析し、決定論的な比較結果を作成しています。"
            ),
            style="InsetBody.TLabel",
            wraplength=840,
            justify="left",
        )
        self._comparison_detail.pack(fill="x", pady=(0, 12), padx=2)
        self._comparison_detail_base_text = (
            f"Baseline: {baseline_run_id}\n"
            f"Target: {target_run_id}\n"
            "Raw Runをworkerで再解析し、決定論的な比較結果を作成しています。"
        )

        card = self._ttk.Frame(shell, style="Card.TFrame", padding=8)
        card.pack(fill="both", expand=True)
        columns = ("metric", "baseline", "target", "delta", "relative", "unit")
        tree = self._ttk.Treeview(card, columns=columns, show="headings", selectmode="browse")
        headings = {
            "metric": "指標",
            "baseline": "Baseline",
            "target": "Target",
            "delta": "差分",
            "relative": "相対差",
            "unit": "単位 / 定義",
        }
        widths = {"metric": 190, "baseline": 105, "target": 105, "delta": 105, "relative": 105, "unit": 170}
        for column in columns:
            tree.heading(column, text=headings[column])
            tree.column(column, width=widths[column], anchor="w", stretch=column in {"metric", "unit"})
        scrollbar = self._ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._comparison_tree = tree
        window.protocol("WM_DELETE_WINDOW", self._close_comparison_window)

    def _close_comparison_window(self) -> None:
        window = self._comparison_window
        self._comparison_window = None
        self._comparison_summary = None
        self._comparison_detail = None
        self._comparison_tree = None
        self._comparison_save_button = None
        self._comparison_view = None
        self._comparison_detail_base_text = ""
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._history_compare_button is not None:
            self._history_compare_button.configure(
                state="normal"
                if len(self._history_selected_run_ids) == 2
                and all(
                    self._history_items.get(run_id) is not None
                    and self._history_items[run_id].has_raw_capture
                    for run_id in self._history_selected_run_ids
                )
                else "disabled"
            )
        if window is not None:
            try:
                window.destroy()
            except self._tk.TclError:
                pass

    def _cancel_history_etl_request(self) -> None:
        event = getattr(self, "_history_etl_cancel_event", None)
        if event is not None:
            event.set()
        self._history_etl_cancel_event = None

    def _close_history_browser(self) -> None:
        window = self._history_window
        self._history_window = None
        self._close_comparison_window()
        self._history_tree = None
        self._history_items.clear()
        self._history_all_items = ()
        self._history_application_var = None
        self._history_state_var = None
        self._history_started_after_var = None
        self._history_started_before_var = None
        self._history_open_button = None
        self._history_export_button = None
        self._history_ai_prompt_button = None
        self._history_ai_prompt_save_button = None
        self._history_compare_button = None
        self._history_frame_time_canvas = None
        self._history_frame_time_summary = None
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if window is not None:
            try:
                window.destroy()
            except self._tk.TclError:
                pass

    def _refresh_history_browser(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        try:
            manifests = self._load_history_manifests()
            items = build_session_browser(manifests)
        except (ArtifactStoreError, CatalogError, OSError, ValueError, VisualizationError) as exc:
            self._history_all_items = ()
            self._history_items.clear()
            for item in tree.get_children():
                tree.delete(item)
            self._history_status.configure(text=f"履歴を読み込めません: {exc}")
            if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
                self._draw_frame_time_canvas(
                    self._history_frame_time_canvas,
                    self._history_frame_time_summary,
                    None,
                )
            return
        self._history_all_items = items
        self._apply_history_filters()

    def _load_history_manifests(self) -> tuple[RunManifest, ...]:
        """Load history from the metadata catalog, rebuilding it from manifests when needed."""

        platform_root = default_platform_root()
        store = FilesystemArtifactStore(platform_root)
        if self._history_catalog is None:
            try:
                self._history_catalog = SQLiteCatalog(platform_root / "catalog.sqlite")
            except CatalogError:
                self._history_catalog = None
                return store.list_manifests()

        catalog = self._history_catalog
        if not self._history_catalog_ready:
            manifests = store.list_manifests()
            try:
                catalog.rebuild(manifests)
            except CatalogError:
                self._history_catalog_ready = False
                return manifests
            self._history_catalog_ready = True
            return manifests
        try:
            return catalog.list_manifests()
        except CatalogError:
            manifests = store.list_manifests()
            try:
                catalog.rebuild(manifests)
            except CatalogError:
                self._history_catalog_ready = False
            else:
                self._history_catalog_ready = True
            return manifests

    def _register_history_manifest(self, manifest: RunManifest | None) -> None:
        """Keep an initialized history catalog current after a successful capture."""

        if manifest is None or self._history_catalog is None or not self._history_catalog_ready:
            return
        try:
            self._history_catalog.register_manifest(manifest)
        except CatalogError:
            self._history_catalog_ready = False

    def _apply_history_filters(self) -> None:
        """Render a filtered manifest projection and invalidate old selection work."""

        tree = self._history_tree
        if tree is None:
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        try:
            application_query = self._history_application_var.get() if self._history_application_var is not None else ""
            state_value = self._history_state_var.get() if self._history_state_var is not None else "すべて"
            started_after = self._parse_history_date(
                self._history_started_after_var.get() if self._history_started_after_var is not None else "",
            )
            started_before = self._parse_history_date(
                self._history_started_before_var.get() if self._history_started_before_var is not None else "",
                end_of_day=True,
            )
            filtered = filter_session_browser(
                self._history_all_items,
                application_query=application_query,
                state=None if state_value in {"", "すべて"} else state_value,
                started_after=started_after,
                started_before=started_before,
            )
        except (ValueError, VisualizationError) as exc:
            self._history_items.clear()
            for item in tree.get_children():
                tree.delete(item)
            self._history_status.configure(text=f"絞り込み条件が不正です: {exc}  ·  一覧をクリアしました")
            self._history_detail.configure(text="日付はYYYY-MM-DD形式で入力してください。条件を修正して再度適用してください。")
            if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
                self._draw_frame_time_canvas(
                    self._history_frame_time_canvas,
                    self._history_frame_time_summary,
                    None,
                )
            return

        for item in tree.get_children():
            tree.delete(item)
        self._history_items = {item.run_id: item for item in filtered}
        for item in filtered:
            started = item.started_at.astimezone().strftime("%Y-%m-%d %H:%M") if item.started_at else "-"
            tree.insert(
                "",
                "end",
                iid=item.run_id,
                values=(item.application_name, item.state, started, item.artifact_count, item.run_id),
            )
        self._history_status.configure(
            text=(
                f"表示 {len(filtered)} / {len(self._history_all_items)}件  ·  "
                "manifestのみ読み込み"
            )
        )
        self._history_detail.configure(text="一覧から計測を選ぶと、Runの保存状態を表示します。")
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )

    def _clear_history_filters(self) -> None:
        for variable in (
            self._history_application_var,
            self._history_started_after_var,
            self._history_started_before_var,
        ):
            if variable is not None:
                variable.set("")
        if self._history_state_var is not None:
            self._history_state_var.set("すべて")
        self._apply_history_filters()

    @staticmethod
    def _parse_history_date(value: str, *, end_of_day: bool = False) -> datetime | None:
        if not isinstance(value, str):
            raise ValueError("日付は文字列で指定してください")
        normalized = value.strip()
        if not normalized:
            return None
        try:
            day = datetime.strptime(normalized, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("日付はYYYY-MM-DD形式で指定してください") from exc
        local_timezone = datetime.now().astimezone().tzinfo
        return datetime.combine(
            day,
            datetime_time.max if end_of_day else datetime_time.min,
            tzinfo=local_timezone,
        )

    def _on_history_selected(self, _event: Any = None) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        selected = tuple(
            item for item in (self._history_items.get(run_id) for run_id in selection) if item is not None
        )
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_ids = tuple(item.run_id for item in selected)
        self._history_selected_run_id = selected[0].run_id if len(selected) == 1 else None
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        history_export_button = getattr(self, "_history_export_button", None)
        if not selected:
            self._history_selected_run_id = None
            if self._history_open_button is not None:
                self._history_open_button.configure(state="disabled")
            if history_export_button is not None:
                history_export_button.configure(state="disabled")
            history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
            if history_ai_prompt_button is not None:
                history_ai_prompt_button.configure(state="disabled")
            history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
            if history_ai_prompt_save_button is not None:
                history_ai_prompt_save_button.configure(state="disabled")
            if self._history_compare_button is not None:
                self._history_compare_button.configure(state="disabled")
            return

        can_open = len(selected) == 1 and selected[0].has_raw_capture
        can_compare = len(selected) == 2 and all(item.has_raw_capture for item in selected)
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal" if can_open else "disabled")
        if history_export_button is not None:
            history_export_button.configure(state="disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal" if can_compare else "disabled")
        if len(selected) == 1:
            item = selected[0]
            environment = item.environment_id or "なし"
            machine = item.machine_id or "なし"
            self._history_detail.configure(
                text=(
                    f"{item.application_name}  ·  状態 {item.state}  ·  "
                    f"Artifact {item.artifact_count}件  ·  Raw {'あり' if item.has_raw_capture else 'なし'}  ·  "
                    f"Analysis {'あり' if item.has_analysis else 'なし'}  ·  Environment {environment}  ·  Machine {machine}\n"
                    f"Run ID: {item.run_id}"
                )
            )
        else:
            names = " / ".join(item.application_name for item in selected)
            self._history_detail.configure(
                text=(
                    f"{len(selected)}件を選択中: {names}\n"
                    "2件選択時は、開始時刻の古いRunをBaseline、新しいRunをTargetとして比較します。"
                )
            )

    def _open_selected_history(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        item = self._history_items.get(selection[0]) if len(selection) == 1 else None
        if item is None or not item.has_raw_capture:
            return
        self._cancel_history_etl_request()
        self._history_request_token += 1
        self._history_reanalysis = None
        self._history_etl_analysis = None
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        request_token = self._history_request_token
        cancellation_event = threading.Event()
        self._history_etl_cancel_event = cancellation_event
        self._history_loading_run_id = item.run_id
        self._history_loading_run_ids = (item.run_id,)
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        self._history_status.configure(text=f"{item.application_name} を再解析しています…")
        self._history_detail.configure(
            text="Raw Runと保存済みETLをworkerで再解析しています。抽出器の処理は履歴選択変更で中止します。"
        )
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )
        worker = threading.Thread(
            target=self._load_history_run,
            args=(item.run_id, request_token, cancellation_event),
            name="PerfLensHistoryAnalysis",
            daemon=True,
        )
        worker.start()

    def _compare_selected_history(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        selected = tuple(
            item for item in (self._history_items.get(run_id) for run_id in selection) if item is not None
        )
        if len(selected) != 2 or not all(item.has_raw_capture for item in selected):
            return
        run_ids = self._comparison_run_ids(selected)
        self._history_selected_run_ids = run_ids
        self._history_selected_run_id = None
        self._history_loading_run_id = None
        self._history_loading_run_ids = run_ids
        self._cancel_history_etl_request()
        self._history_etl_analysis = None
        self._open_comparison_window(*run_ids)
        self._history_request_token += 1
        request_token = self._history_request_token
        self._history_status.configure(text="2つのRunを比較しています…")
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        worker = threading.Thread(
            target=self._load_history_comparison,
            args=(run_ids, request_token),
            name="PerfLensHistoryComparison",
            daemon=True,
        )
        worker.start()

    @staticmethod
    def _comparison_run_ids(items: tuple[SessionBrowserItem, ...]) -> tuple[str, str]:
        """Choose a deterministic Baseline (old) and Target (new) pair."""

        if len(items) != 2:
            raise ValueError("比較対象は2件必要です")
        ordered = sorted(
            items,
            key=lambda item: (
                item.started_at.timestamp() if item.started_at is not None else float("-inf"),
                item.run_id,
            ),
        )
        return ordered[0].run_id, ordered[1].run_id

    def _load_history_run(
        self,
        run_id: str,
        request_token: int,
        cancellation_event: threading.Event | None = None,
    ) -> None:
        try:
            from .visualization import build_frame_time_view

            store = FilesystemArtifactStore(default_platform_root())
            result = ReanalysisService(store).analyze(run_id)
            view = build_frame_time_view(result.manifest, result.dataset, result.report)
            try:
                etl_analysis = EtlHistoryAnalysisService(store).analyze(
                    run_id,
                    cancellation_event=cancellation_event,
                )
            except Exception:
                etl_analysis = skipped_outcome("failed", "analysis_failed", run_id=run_id)
        except Exception as exc:
            self._worker_events.put(("history_failed", (run_id, request_token, exc)))
        else:
            self._worker_events.put(("history_succeeded", (run_id, request_token, view, result, etl_analysis)))

    def _load_history_comparison(self, run_ids: tuple[str, str], request_token: int) -> None:
        try:
            store = FilesystemArtifactStore(default_platform_root())
            service = ReanalysisService(store)
            inputs: list[ComparisonInput] = []
            for run_id in run_ids:
                result = service.analyze(run_id)
                inputs.append(
                    ComparisonInput(
                        result.manifest.run,
                        result.manifest.environment,
                        result.manifest.machine,
                        result.report,
                    )
                )
            comparison = DeterministicComparisonEngine().compare(inputs[0], inputs[1])
            view = build_comparison_view(comparison)
        except Exception as exc:
            self._worker_events.put(("history_comparison_failed", (run_ids, request_token, exc)))
        else:
            self._worker_events.put(("history_comparison_succeeded", (run_ids, request_token, view)))

    def _finish_history_succeeded(
        self,
        run_id: str,
        request_token: int,
        view: FrameTimeView,
        reanalysis: ReanalysisResult | None = None,
        etl_analysis: EtlAnalysisOutcome | None = None,
    ) -> None:
        if (
            self._history_loading_run_id != run_id
            or self._history_selected_run_id != run_id
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = reanalysis
        self._history_etl_analysis = etl_analysis
        if self._history_window is None or self._history_tree is None:
            return
        item = self._history_items.get(run_id)
        if item is None:
            return
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal")
        history_export_button = getattr(self, "_history_export_button", None)
        if history_export_button is not None:
            history_export_button.configure(state="normal" if reanalysis is not None else "disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="normal" if reanalysis is not None else "disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="normal" if reanalysis is not None else "disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(
                state="normal"
                if len(self._history_selected_run_ids) == 2
                and all(
                    self._history_items.get(run_id) is not None
                    and self._history_items[run_id].has_raw_capture
                    for run_id in self._history_selected_run_ids
                )
                else "disabled"
            )
        self._history_status.configure(text=f"{item.application_name} の再解析が完了しました")
        detail = (
            f"Run ID: {run_id}  ·  {view.total_samples:,} samples  ·  "
            f"p95 {view.frame_time_p95_ms:.1f} ms"
            if view.frame_time_p95_ms is not None
            else f"Run ID: {run_id}  ·  {view.total_samples:,} samples"
        )
        etl_detail = _etl_analysis_summary(etl_analysis)
        if etl_detail:
            detail += "\n\n" + etl_detail
        self._history_detail.configure(text=detail)
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                view,
            )

    def _finish_history_comparison_succeeded(
        self,
        run_ids: tuple[str, str],
        request_token: int,
        view: ComparisonView,
    ) -> None:
        if (
            self._history_loading_run_ids != run_ids
            or self._history_selected_run_ids != run_ids
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_ids = None
        self._comparison_view = view
        if self._history_window is None or self._comparison_window is None or self._comparison_tree is None:
            return
        baseline = self._history_items.get(view.baseline_run_id)
        target = self._history_items.get(view.target_run_id)
        if baseline is None or target is None:
            return
        for item in self._comparison_tree.get_children():
            self._comparison_tree.delete(item)
        for metric in view.metrics:
            self._comparison_tree.insert(
                "",
                "end",
                values=(
                    metric.key,
                    self._format_comparison_value(metric.baseline_value),
                    self._format_comparison_value(metric.target_value),
                    self._format_comparison_value(metric.delta),
                    self._format_comparison_relative(metric.relative_delta),
                    f"{metric.unit} / {metric.definition_version}",
                ),
            )
        if self._comparison_summary is not None:
            self._comparison_summary.configure(
                text="比較可能" if view.compatible else "比較注意 / 非互換",
                foreground=_COLORS["accent"] if view.compatible else _COLORS["warning"],
            )
        warning_text = ""
        if view.warnings:
            warning_text = "\n警告:\n" + "\n".join(
                f"{'⚠' if warning.blocking else '・'} {warning.code}: {warning.message}"
                for warning in view.warnings
            )
        self._comparison_detail_base_text = (
            f"Baseline  {baseline.application_name}  ({view.baseline_run_id})\n"
            f"Target    {target.application_name}  ({view.target_run_id})\n"
            f"{len(view.metrics)} metrics  ·  定義・単位・証拠を保持した比較結果"
            f"{warning_text}"
        )
        self._comparison_detail.configure(text=self._comparison_detail_base_text)
        if self._comparison_save_button is not None:
            self._comparison_save_button.configure(state="normal")
        self._history_status.configure(text="Run比較が完了しました")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal")

    def _finish_history_comparison_failed(
        self,
        run_ids: tuple[str, ...],
        request_token: int,
        error: BaseException,
    ) -> None:
        if (
            self._history_loading_run_ids != run_ids
            or self._history_selected_run_ids != run_ids
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_ids = None
        self._comparison_view = None
        if self._comparison_save_button is not None:
            self._comparison_save_button.configure(state="disabled")
        if self._comparison_window is None:
            return
        if self._comparison_summary is not None:
            self._comparison_summary.configure(text="比較に失敗しました", foreground=_COLORS["danger"])
        if self._comparison_detail is not None:
            self._comparison_detail.configure(text=f"Run比較を完了できませんでした。\n{error}")
        self._history_status.configure(text="Run比較に失敗しました")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal")

    @staticmethod
    def _format_comparison_value(value: int | float | None) -> str:
        if value is None:
            return "—"
        return f"{float(value):.3f}" if abs(float(value)) < 100 else f"{float(value):.1f}"

    @staticmethod
    def _format_comparison_relative(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value * 100:+.2f}%"

    def _finish_history_failed(self, run_id: str, request_token: int, error: BaseException) -> None:
        if (
            self._history_loading_run_id != run_id
            or self._history_selected_run_id != run_id
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        if request_token == self._history_request_token:
            self._history_etl_cancel_event = None
        if self._history_window is None:
            return
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="disabled")
        self._history_status.configure(text="履歴の再解析に失敗しました")
        self._history_detail.configure(text=f"Run ID: {run_id}\n{error}")
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )

    def _copy_ai_prompt(self) -> None:
        result = self._last_result
        if result is None:
            return
        try:
            prompt = result.paths.ai_prompt_path.read_text(encoding="utf-8")
            self.root.clipboard_clear()
            self.root.clipboard_append(prompt)
            self._set_status("AI分析文をクリップボードへコピーしました")
        except (OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("コピーできません", str(exc))

    def _save_ai_prompt(self) -> None:
        """Save the completed session's existing AI handoff without reading Raw."""

        result = self._last_result
        if result is None:
            self._messagebox.showinfo(
                "AI分析文を保存できません",
                "計測結果がないため、AI分析文を保存できません。",
            )
            return
        try:
            prompt_path = result.paths.ai_prompt_path
            if prompt_path.is_symlink() or not prompt_path.is_file():
                raise OSError("AI分析文ファイルが通常のファイルではありません")
            prompt = prompt_path.read_text(encoding="utf-8")
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens AI分析文を保存",
                defaultextension=".md",
                filetypes=(
                    ("Markdownファイル", "*.md"),
                    ("テキストファイル", "*.txt"),
                    ("すべてのファイル", "*.*"),
                ),
                initialfile=f"{result.paths.session_id}-ai-analysis.md",
            )
        except (OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            output = write_text_export(
                selected,
                prompt,
                protected_roots=(default_platform_root(), self._session_root, result.paths.directory),
            )
        except (AutomationError, OSError, TypeError, UnicodeError, ValueError) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        self._set_status(f"AI分析文を保存しました  ·  {output}")
        base_text = getattr(self, "_result_output_base_text", "")
        self._result_output.configure(text=f"{base_text}\nAI分析文  {output}")

    def _save_summary_json(self) -> None:
        """Save the completed Run's bounded, Raw-free summary from the GUI."""

        result = self._last_result
        reanalysis = result.platform_reanalysis if result is not None else None
        if result is None or reanalysis is None:
            self._messagebox.showinfo(
                "概要JSONを保存できません",
                "Platform解析結果がないため、Raw-free概要JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens概要JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile=f"{result.paths.session_id}-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            payload = build_run_export(reanalysis)
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root, result.paths.directory),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("概要JSONを保存できません", str(exc))
            return
        self._set_status(f"概要JSONを保存しました  ·  {output}")
        base_text = getattr(self, "_result_output_base_text", "")
        suffix = f"\n概要JSON  {output}"
        self._result_output.configure(text=f"{base_text}{suffix}")

    def _save_history_run_json(self) -> None:
        """Save a worker-produced historical Run result without rereading Raw."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "Run JSONを保存できません",
                "単一Runの再解析が完了していないため、Run JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens Run JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile="perflens-run-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            payload = build_run_export(reanalysis)
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("Run JSONを保存できません", str(exc))
            return
        self._set_status(f"Run JSONを保存しました  ·  {output}")
        history_status = getattr(self, "_history_status", None)
        if history_status is not None:
            history_status.configure(text=f"Run JSONを保存しました  ·  {output}")

    def _copy_history_ai_prompt(self) -> None:
        """Copy a source-neutral historical Run prompt without rereading Raw."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "AI分析文をコピーできません",
                "単一Runの再解析が完了していないため、AI分析文を作成できません。",
            )
            return
        try:
            prompt = generate_reanalysis_ai_prompt(reanalysis)
            self.root.clipboard_clear()
            self.root.clipboard_append(prompt)
        except (AiPromptError, OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("AI分析文をコピーできません", str(exc))
            return
        self._set_status("履歴RunのAI分析文をクリップボードへコピーしました")

    def _save_history_ai_prompt(self) -> None:
        """Save a historical Run prompt without rereading Raw or CSV."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "AI分析文を保存できません",
                "単一Runの再解析が完了していないため、AI分析文を保存できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens AI分析文を保存",
                defaultextension=".md",
                filetypes=(
                    ("Markdownファイル", "*.md"),
                    ("テキストファイル", "*.txt"),
                    ("すべてのファイル", "*.*"),
                ),
                initialfile="perflens-ai-analysis.md",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            prompt = generate_reanalysis_ai_prompt(reanalysis)
            output = write_text_export(
                selected,
                prompt,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (
            AiPromptError,
            AutomationError,
            OSError,
            TypeError,
            UnicodeError,
            ValueError,
        ) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        self._set_status(f"履歴RunのAI分析文を保存しました  ·  {output}")
        history_status = getattr(self, "_history_status", None)
        if history_status is not None:
            history_status.configure(text=f"AI分析文を保存しました  ·  {output}")

    def _save_comparison_json(self) -> None:
        """Save the current validated comparison view without opening Raw Storage."""

        view = getattr(self, "_comparison_view", None)
        if view is None:
            self._messagebox.showinfo(
                "比較JSONを保存できません",
                "比較が完了していないため、比較JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens比較JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile="perflens-comparison-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            payload = build_comparison_export(view)
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("比較JSONを保存できません", str(exc))
            return
        self._set_status(f"比較JSONを保存しました  ·  {output}")
        base_text = getattr(self, "_comparison_detail_base_text", "")
        self._comparison_detail.configure(text=f"{base_text}\n比較JSON  {output}")

    def _open_session_folder(self) -> None:
        result = self._last_result
        if result is None:
            return
        try:
            if os.name == "nt":
                os.startfile(str(result.paths.directory))  # type: ignore[attr-defined]
            else:
                self._messagebox.showinfo(
                    "PerfLens",
                    f"セッション保存先:\n{result.paths.directory}",
                )
        except OSError as exc:
            self._messagebox.showerror("フォルダーを開けません", str(exc))

    def _on_escape(self, _event: Any = None) -> str | None:
        if self._state == "capturing":
            self._stop()
            return "break"
        if self._state == "preparing":
            self._cancel_preparing_capture()
            return "break"
        return None

    def _on_refresh_key(self, _event: Any = None) -> str:
        self._refresh()
        return "break"

    def _set_state(self, state: UiState) -> None:
        self._state = state
        page_state = "capturing" if state in {"preparing", "capturing", "analyzing"} else state
        for name, page in self._pages.items():
            page.pack_forget()
            if name == page_state:
                page.pack(fill="both", expand=True)

        order = {
            "selecting": 0,
            "preparing": 1,
            "capturing": 1,
            "analyzing": 1,
            "results": 2,
        }
        current = order[state]
        for name, (number_label, title_label) in self._steps.items():
            step_index = order[name]
            if step_index == current:
                style = "StepActive.TLabel"
            elif step_index < current:
                style = "StepDone.TLabel"
            else:
                style = "StepIdle.TLabel"
            number_label.configure(style=style)
            title_label.configure(style=style)
        self._header_status.configure(
            text={
                "selecting": "READY",
                "preparing": "PREPARING",
                "capturing": "CAPTURING",
                "analyzing": "ANALYZING",
                "results": "COMPLETE",
            }[state]
        )

    def _cancel_capture_timers(self) -> None:
        for attribute in (
            "_capture_clock_after_id",
            "_capture_start_after_id",
        ):
            after_id = getattr(self, attribute)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except self._tk.TclError:
                    pass
                setattr(self, attribute, None)
        self._capture_started_monotonic = None

    def _cancel_preparing_capture(self) -> None:
        """Cancel the hidden pre-capture phase without creating a session."""

        if self._state != "preparing":
            return
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._pending_candidate = None
        self._capture_pid = None
        self._capture_focus_warning = None
        self._orchestrator = None
        self._handle = None
        self._restore_window()
        self._set_state("selecting")
        self._set_status("計測準備をキャンセルしました")
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="disabled")

    def _restore_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
        except self._tk.TclError:
            pass

    def _set_status(self, message: str) -> None:
        self._status.configure(text=message)

    def _set_text(self, widget: Any, message: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", message)
        widget.configure(state="disabled")

    def _show_selection_error(self, message: str) -> None:
        self._show_result(message)

    def _show_result(self, message: str) -> None:
        # Keep a compact diagnostic area on the selection page for errors and
        # empty lists without adding another modal window.
        if not hasattr(self, "_result_placeholder"):
            self._result_placeholder = self._tk.Text(
                self._pages["selecting"],
                height=2,
                state="disabled",
                wrap="word",
                background=_COLORS["background"],
                foreground=_COLORS["muted"],
                relief="flat",
                borderwidth=0,
                highlightthickness=0,
                font=(_FONT, 9),
            )
            self._result_placeholder.pack(fill="x", pady=(8, 0))
        self._set_text(self._result_placeholder, message)

    def _close(self) -> None:
        if self._handle is not None:
            self._messagebox.showinfo("PerfLens", "計測を終了してから閉じてください")
            return
        if self._state == "preparing":
            self._cancel_preparing_capture()
        self._stop_hotkey.stop()
        if self._history_window is not None:
            self._close_history_browser()
        if self._history_catalog is not None:
            self._history_catalog.close()
            self._history_catalog = None
            self._history_catalog_ready = False
        if self._worker_poll_after_id is not None:
            try:
                self.root.after_cancel(self._worker_poll_after_id)
            except self._tk.TclError:
                pass
            self._worker_poll_after_id = None
        self.root.destroy()


__all__ = ["PerfLensApp", "run_gui"]
