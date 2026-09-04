"""Minimal desktop flow for selecting, measuring, and reviewing a game."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any

from .bundle import BundleError
from .cli import _find_bundled_presentmon
from .collector import CaptureError, PresentMonCliCollector
from .processes import ProcessCandidate, ProcessDiscoveryError, WindowsProcessProvider
from .session import SessionError, SessionHandle, SessionOrchestrator, SessionResult


def run_gui(session_root: str | Path = "sessions") -> int:
    """Run the optional Tkinter desktop UI."""

    try:
        import tkinter as tk
        from tkinter import messagebox
        from tkinter import ttk
    except ImportError as exc:
        raise RuntimeError("Tkinterが利用できないためGUIを起動できません") from exc

    root = tk.Tk()
    PerfLensApp(root, session_root, tk=tk, messagebox=messagebox, ttk=ttk)
    root.mainloop()
    return 0


class PerfLensApp:
    """Tkinter application kept thin around the platform-independent session core."""

    def __init__(self, root: Any, session_root: str | Path, *, tk: Any, messagebox: Any, ttk: Any) -> None:
        self.root = root
        self._tk = tk
        self._messagebox = messagebox
        self._ttk = ttk
        self._session_root = Path(session_root).expanduser()
        self._provider: WindowsProcessProvider | None = None
        self._candidates: dict[str, ProcessCandidate] = {}
        self._orchestrator: SessionOrchestrator | None = None
        self._handle: SessionHandle | None = None
        self._worker_events: queue.Queue[tuple[str, SessionResult | BaseException]] = queue.Queue()

        root.title("PerfLens")
        root.geometry("980x600")
        root.minsize(760, 460)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._build_widgets()
        self._initialize_provider()
        # Keep all Tk calls on the main thread.  Worker threads only place
        # completed capture results on the queue below.
        root.after(50, self._poll_worker_events)

    def _build_widgets(self) -> None:
        top = self._ttk.Frame(self.root, padding=12)
        top.pack(fill="x")
        self._ttk.Label(
            top,
            text="ゲームを選択して計測し、停止後にボトルネックを解析します",
        ).pack(side="left")
        self._refresh_button = self._ttk.Button(top, text="候補を更新", command=self._refresh)
        self._refresh_button.pack(side="right")

        table_frame = self._ttk.Frame(self.root, padding=(12, 0, 12, 8))
        table_frame.pack(fill="both", expand=True)
        columns = ("score", "pid", "name", "window", "path", "reasons")
        self._tree = self._ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "score": "候補スコア",
            "pid": "PID",
            "name": "プロセス",
            "window": "ウィンドウ",
            "path": "実行ファイル",
            "reasons": "候補理由",
        }
        widths = {"score": 90, "pid": 70, "name": 180, "window": 180, "path": 260, "reasons": 260}
        for column in columns:
            self._tree.heading(column, text=headings[column])
            self._tree.column(column, width=widths[column], anchor="w")
        scrollbar = self._ttk.Scrollbar(table_frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        actions = self._ttk.Frame(self.root, padding=(12, 0, 12, 8))
        actions.pack(fill="x")
        self._start_button = self._ttk.Button(actions, text="計測開始", command=self._start)
        self._start_button.pack(side="left")
        self._stop_button = self._ttk.Button(actions, text="計測終了・解析", command=self._stop, state="disabled")
        self._stop_button.pack(side="left", padx=(8, 0))
        self._status = self._ttk.Label(actions, text="準備中")
        self._status.pack(side="left", padx=(16, 0))

        result_frame = self._ttk.LabelFrame(self.root, text="解析結果", padding=8)
        result_frame.pack(fill="x", padx=12, pady=(0, 12))
        self._result = self._tk.Text(result_frame, height=7, state="disabled", wrap="word")
        self._result.pack(fill="x")

    def _initialize_provider(self) -> None:
        try:
            self._provider = WindowsProcessProvider()
        except ProcessDiscoveryError as exc:
            self._set_status(str(exc))
            self._show_result("Windows上で起動してください。\n" + str(exc))
            self._refresh_button.configure(state="disabled")
            self._start_button.configure(state="disabled")
            return
        self._refresh()

    def _refresh(self) -> None:
        if self._provider is None or self._handle is not None:
            return
        try:
            candidates = self._provider.list_candidates()
        except ProcessDiscoveryError as exc:
            self._set_status(str(exc))
            return
        for item in self._tree.get_children():
            self._tree.delete(item)
        self._candidates.clear()
        for index, candidate in enumerate(candidates):
            item_id = f"candidate-{index}"
            identity = candidate.identity
            self._tree.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    candidate.score,
                    identity.pid,
                    identity.name,
                    candidate.window_title or "-",
                    identity.executable_path or "-",
                    ", ".join(candidate.reasons),
                ),
            )
            self._candidates[item_id] = candidate
        self._set_status(f"ゲーム候補: {len(candidates)}件")

    def _start(self) -> None:
        selection = self._tree.selection()
        candidate = self._candidates.get(selection[0]) if selection else None
        if candidate is None:
            self._messagebox.showinfo("PerfLens", "計測するゲーム候補を選択してください")
            return
        if self._provider is None:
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
            self._orchestrator = SessionOrchestrator(
                self._session_root,
                self._provider,
                collector,
            )
            self._handle = self._orchestrator.start_candidate(candidate)
        except (BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._orchestrator = None
            self._handle = None
            self._messagebox.showerror("計測を開始できません", str(exc))
            self._set_status("準備完了")
            return
        self._refresh_button.configure(state="disabled")
        self._start_button.configure(state="disabled")
        self._stop_button.configure(state="normal")
        self._set_status(f"計測中: {candidate.identity.name} (PID {candidate.identity.pid})")
        self._show_result("計測中です。ゲームを操作し、終わったら「計測終了・解析」を押してください。")

    def _stop(self) -> None:
        orchestrator = self._orchestrator
        handle = self._handle
        if orchestrator is None or handle is None:
            return
        self._stop_button.configure(state="disabled")
        self._set_status("PresentMonを停止し、CSVを解析しています…")
        worker = threading.Thread(
            target=self._finish_capture,
            args=(orchestrator, handle),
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
            if event == "succeeded" and isinstance(value, SessionResult):
                self._finish_succeeded(value)
            elif event == "failed" and isinstance(value, BaseException):
                self._finish_failed(value)
            else:
                self._finish_failed(RuntimeError("GUI worker returned an invalid result"))
        self.root.after(50, self._poll_worker_events)

    def _finish_succeeded(self, result: SessionResult) -> None:
        summary = result.analysis.summary
        evidence = "\n".join(f"- {item.message}" for item in result.diagnostic.evidence[:5])
        warnings = "\n".join(f"警告: {warning}" for warning in result.warnings)
        warning_block = f"{warnings}\n\n" if warnings else ""
        self._show_result(
            f"診断: {result.diagnostic.title}\n"
            f"確信度: {result.diagnostic.confidence}\n"
            f"平均FPS: {summary.average_fps:.2f}\n"
            f"フレームタイム p95: {summary.frame_time_p95_ms:.2f} ms\n"
            f"スタッター候補: {len(result.analysis.stutter_candidates)}件\n\n"
            f"根拠:\n{evidence}\n\n"
            f"{warning_block}"
            f"CSV: {result.paths.capture_path}\n"
            f"AI詳細分析文: {result.paths.ai_prompt_path}"
        )
        self._set_status("解析完了")
        self._handle = None
        self._orchestrator = None
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="normal")

    def _finish_failed(self, error: BaseException) -> None:
        self._set_status("計測または解析に失敗しました")
        self._show_result(str(error))
        self._handle = None
        self._orchestrator = None
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="normal")

    def _set_status(self, message: str) -> None:
        self._status.configure(text=message)

    def _show_result(self, message: str) -> None:
        self._result.configure(state="normal")
        self._result.delete("1.0", "end")
        self._result.insert("1.0", message)
        self._result.configure(state="disabled")

    def _close(self) -> None:
        if self._handle is not None:
            self._messagebox.showinfo("PerfLens", "計測を終了してから閉じてください")
            return
        self.root.destroy()


__all__ = ["PerfLensApp", "run_gui"]
