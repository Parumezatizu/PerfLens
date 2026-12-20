"""Map completed analysis to Qt properties; never infer a diagnosis here."""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, Callable, NamedTuple

from .analysis import AnalysisPipeline
from .diagnostics import BottleneckAnalyzer
from .presentation import (
    analyze_capture_file_with_data,
    build_demo_capture,
    build_presentation,
    capture_display_label,
)
from .qml_viewmodels import ChartSeries, ChartWindow, results_summary

LOGGER = logging.getLogger(__name__)

_SAMPLE_LABEL = "サンプルデータ（ゲーム不要）"


class _LoadedResults(NamedTuple):
    summary: dict[str, str]
    series: ChartSeries
    window: ChartWindow
    prompt: str = ""


def _ai_prompt(capture, analysis, diagnostic, session_id: str | None = None) -> str:
    """Build the offline AI prompt; failure must not break the result screen."""

    from .ai_export import AiAnalysisPromptBuilder

    try:
        return AiAnalysisPromptBuilder().build(
            capture, analysis, diagnostic, session_id=session_id
        )
    except Exception:
        return ""


def _read_results(path: str) -> _LoadedResults:
    presentation, capture, analysis = analyze_capture_file_with_data(
        path, source_label=capture_display_label(path)
    )
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    loaded = _map_results(
        presentation, capture, analysis, _ai_prompt(capture, analysis, diagnostic)
    )
    loaded[0]["session_file"] = Path(path).name
    if presentation.warnings:
        loaded[0]["session_note"] = "注意: " + " / ".join(presentation.warnings[:3])
    return loaded


def _read_sample() -> _LoadedResults:
    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    presentation = build_presentation(
        capture, analysis, diagnostic, source_label=_SAMPLE_LABEL, kind="sample"
    )
    return _map_results(
        presentation, capture, analysis, _ai_prompt(capture, analysis, diagnostic)
    )


def _manifest_label(manifest: Any) -> str:
    environment = getattr(manifest, "environment", None)
    name = getattr(environment, "application_name", None) if environment is not None else None
    if isinstance(name, str) and name.strip():
        return name
    run = getattr(manifest, "run", None)
    run_id = getattr(run, "run_id", None)
    return run_id if isinstance(run_id, str) and run_id else "保存済みRun"


def _read_manifest_run(
    manifest: Any, platform_root: Path | str | None = None,
) -> _LoadedResults:
    """Read the same analysis window used by comparison and initial capture."""

    from .artifact_store import FilesystemArtifactStore
    from .normalizer import PresentMonNormalizer
    from .presentation import MAX_CSV_BYTES
    from .session import default_platform_root

    raw = [item for item in manifest.artifacts if item.role == "raw_capture" and item.source == "presentmon"]
    if len(raw) != 1:
        raise ValueError("PresentMonのRawデータが一意に特定できません")
    if raw[0].size_bytes is None or raw[0].size_bytes > MAX_CSV_BYTES:
        raise ValueError("CSVのサイズが不明または上限を超えています")
    store = FilesystemArtifactStore(platform_root or default_platform_root())
    capture = PresentMonNormalizer().read_capture(raw[0], store, manifest.artifacts)
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    trim = manifest.environment.attributes.get("edge_trim_seconds") if manifest.environment else None
    notes = (f"前後{float(trim):g}秒を計測対象から除外しました。",) if trim else ()
    presentation = build_presentation(
        capture, analysis, diagnostic, source_label=_manifest_label(manifest), notes=notes, kind="csv"
    )
    return _map_results(presentation, capture, analysis, _ai_prompt(capture, analysis, diagnostic))


def _session_label(result: Any) -> str:
    manifest = getattr(result, "platform_manifest", None)
    environment = getattr(manifest, "environment", None) if manifest is not None else None
    name = getattr(environment, "application_name", None) if environment is not None else None
    if isinstance(name, str) and name.strip():
        return name
    session_id = getattr(getattr(result, "paths", None), "session_id", None)
    return session_id if isinstance(session_id, str) and session_id else "計測"


_ETL_STATUS_LABELS = {
    "analyzed": "解析済み",
    "reused": "保存済み結果を再利用",
    "skipped": "スキップ",
    "unavailable": "利用不可",
    "resource_rejected": "資源上限により見送り",
    "failed": "解析失敗",
}

_ETL_REASON_LABELS = {
    "extractor_unavailable": "TraceProcessing抽出器を利用できません",
    "extractor_platform_unavailable": "ETL再抽出はWindowsでのみ利用できます",
    "source_etl_unavailable": "Runに利用可能なETL Artifactがありません",
    "source_etl_ambiguous": "Runに複数のETL Artifactがあり選択できません",
    "etl_size_limit": "ETLが製品解析のサイズ上限を超えています",
    "extractor_resource_limit": "安全なメモリ余裕がないため抽出を見送りました",
    "extractor_timeout": "ETL抽出が時間上限に達しました",
    "extractor_failed": "ETLを再抽出できませんでした",
    "analysis_failed": "ETL分類を作成できませんでした",
}


def _session_note(result: Any) -> str:
    """Bounded session-level facts the pocket result card should surface."""

    lines: list[str] = []
    warnings = tuple(getattr(result, "warnings", ()) or ())
    if warnings:
        lines.append("注意: " + " / ".join(str(item) for item in warnings[:3]))
    etl = getattr(result, "etl_analysis", None)
    if etl is not None:
        status = str(getattr(etl, "status", ""))
        label = _ETL_STATUS_LABELS.get(status, status or "利用不可")
        if status in {"analyzed", "reused"}:
            candidates = len(getattr(etl, "candidates", ()) or ())
            lines.append(f"ETL詳細解析: {label} · 候補{candidates}件")
        else:
            reason = _ETL_REASON_LABELS.get(str(getattr(etl, "reason_code", "")), "")
            lines.append(f"ETL詳細解析: {label}" + (f"（{reason}）" if reason else ""))
    correlation = getattr(result, "etw_correlation", None)
    if correlation is not None:
        status = str(getattr(correlation, "status", ""))
        if status and status != "ok":
            lines.append(f"ETW相関: {status}")
    return "\n".join(lines)


def _read_session(result: Any, note: str = "") -> _LoadedResults:
    presentation = build_presentation(
        result.capture,
        result.analysis,
        result.diagnostic,
        source_label=_session_label(result),
        warnings=tuple(getattr(result, "warnings", ())),
        path=getattr(getattr(result, "paths", None), "capture_path", None),
        kind="session",
    )
    loaded = _map_results(
        presentation,
        result.capture,
        result.analysis,
        _ai_prompt(
            result.capture,
            result.analysis,
            result.diagnostic,
            session_id=getattr(getattr(result, "paths", None), "session_id", None),
        ),
    )
    parts = [item for item in (note, _session_note(result)) if item]
    if parts:
        loaded[0]["session_note"] = "\n".join(parts)
    session_id = getattr(getattr(result, "paths", None), "session_id", None)
    if isinstance(session_id, str):
        loaded[0]["session_id"] = session_id
    return loaded


def _map_results(presentation, capture, analysis, prompt: str = "") -> _LoadedResults:
    summary = results_summary(presentation)
    duration = 0.0
    if len(capture.samples) > 1:
        duration = max(0.0, capture.samples[-1].time_seconds - capture.samples[0].time_seconds)
    summary.update(
        title=presentation.title,
        subtitle=presentation.summary,
        source=presentation.source_label,
        confidence=presentation.confidence_label,
        evidence=list(presentation.evidence),
        limitations=list(presentation.limitations),
        recommendations=list(presentation.recommendations),
        duration_text=f"{duration:.1f} 秒" if duration else "—",
        sample_count=f"{len(capture.samples):,}",
        stutter_count=f"{len(analysis.stutter_candidates):,}",
    )
    series = ChartSeries(capture, analysis)
    return _LoadedResults(summary, series, series.window(*series.bounds()), prompt)


class ResultsBridge:
    """Own the QObject exposed as the ``results`` QML context property."""

    def __init__(self, *, platform_root: Path | None = None) -> None:
        from PySide6.QtCore import (
            QObject, Property, QRunnable, QThreadPool, Qt, QUrl, Signal, Slot,
        )

        class _ReadJob(QRunnable):
            def __init__(self, read: Callable[[], _LoadedResults], done):
                super().__init__()
                self.read = read
                self.done = done

            def run(self) -> None:
                try:
                    loaded = self.read()
                except Exception as exc:
                    self.done.emit(None, f"読み込めませんでした: {exc}")
                else:
                    self.done.emit(loaded, "")

        class _EnvReadJob(QRunnable):
            """CSV read that also collects worker-side environment findings."""

            def __init__(self, read: Callable[[], tuple[_LoadedResults, Any]], done):
                super().__init__()
                self.read = read
                self.done = done

            def run(self) -> None:
                try:
                    loaded, environment = self.read()
                except Exception as exc:
                    self.done.emit(None, None, f"読み込めませんでした: {exc}")
                else:
                    self.done.emit(loaded, environment, "")

        root_directory = platform_root

        class _SaveJob(QRunnable):
            def __init__(self, path: Path, label: str, done) -> None:
                super().__init__()
                self.path = path
                self.label = label
                self.done = done

            def run(self) -> None:
                try:
                    from .artifact_store import FilesystemArtifactStore
                    from .csv_import import import_csv_run
                    from .session import default_platform_root

                    store = FilesystemArtifactStore(root_directory or default_platform_root())
                    manifest = import_csv_run(store, self.path, application_name=self.label)
                except Exception as exc:
                    self.done.emit(None, exc)
                else:
                    self.done.emit(manifest, None)

        class _Bridge(QObject):
            changed = Signal()
            chartChanged = Signal()
            busyChanged = Signal()
            runSaved = Signal()
            promptStateChanged = Signal()
            _promptDone = Signal(object, str)
            _readDone = Signal(object, str)
            _envReadDone = Signal(object, object, str)
            _saveDone = Signal(object, object)

            def __init__(self) -> None:
                super().__init__()
                self._summary: dict[str, str] = {}
                self._series: ChartSeries | None = None
                self._window = ChartWindow(0.0, 1.0, [], [], [], [])
                self._note = ""
                self._busy = False
                self._target_name = ""
                self._save_path: Path | None = None
                self._save_label = ""
                self._saved = False
                self._saving = False
                self._save_error = ""
                self._ai_prompt = ""
                self._prompt_state = ""
                self._prompt_token = None
                self._session_dir = None
                self._promptDone.connect(self._finish_prompt, Qt.ConnectionType.QueuedConnection)
                self._environment = None
                self._environment_checked = False
                self._pending_limitation = ""
                self._load_callback: Callable[[bool, str], None] | None = None
                self._pool = QThreadPool(self)
                self._readDone.connect(self._finish_load, Qt.ConnectionType.QueuedConnection)
                self._envReadDone.connect(
                    self._finish_env_load, Qt.ConnectionType.QueuedConnection
                )
                self._saveDone.connect(self._finish_save, Qt.ConnectionType.QueuedConnection)

            title = Property(str, lambda self: self._summary.get("title", ""), notify=changed)
            subtitle = Property(str, lambda self: self._summary.get("subtitle", ""), notify=changed)
            source = Property(str, lambda self: self._summary.get("source", ""), notify=changed)
            confidence = Property(str, lambda self: self._summary.get("confidence", ""), notify=changed)
            average_fps = Property(str, lambda self: self._summary.get("average_fps", "—"), notify=changed)
            low1_fps = Property(str, lambda self: self._summary.get("one_percent_low", "—"), notify=changed)
            p95_ms = Property(str, lambda self: self._summary.get("p95_ms", "—"), notify=changed)
            note = Property(str, lambda self: self._note, notify=changed)
            evidence = Property("QVariantList", lambda self: self._summary.get("evidence", []), notify=changed)
            limitations = Property("QVariantList", lambda self: self._summary.get("limitations", []), notify=changed)
            recommendations = Property("QVariantList", lambda self: self._summary.get("recommendations", []), notify=changed)
            durationText = Property(str, lambda self: self._summary.get("duration_text", "—"), notify=changed)
            sampleCount = Property(str, lambda self: self._summary.get("sample_count", "—"), notify=changed)
            stutterCount = Property(str, lambda self: self._summary.get("stutter_count", "0"), notify=changed)
            sessionId = Property(str, lambda self: self._summary.get("session_id", ""), notify=changed)
            sessionFile = Property(str, lambda self: self._summary.get("session_file", ""), notify=changed)
            canSaveRun = Property(
                bool,
                lambda self: self._save_path is not None and not self._saved
                and not self._saving and not self._busy,
                notify=changed,
            )
            promptState = Property(str, lambda self: self._prompt_state, notify=promptStateChanged)
            savingRun = Property(bool, lambda self: self._saving, notify=changed)
            savedRun = Property(bool, lambda self: self._saved, notify=changed)
            saveNote = Property(str, lambda self: self._save_error, notify=changed)
            sessionNote = Property(str, lambda self: self._summary.get("session_note", ""), notify=changed)
            canCopyAiPrompt = Property(bool, lambda self: bool(self._ai_prompt), notify=changed)
            environmentChecked = Property(
                bool, lambda self: self._environment_checked, notify=changed
            )
            environmentFindings = Property(
                "QVariantList",
                lambda self: [
                    finding.to_payload()
                    for finding in (
                        self._environment.findings if self._environment is not None else ()
                    )
                ],
                notify=changed,
            )
            ready = Property(bool, lambda self: self._series is not None, notify=changed)
            busy = Property(bool, lambda self: self._busy, notify=busyChanged)
            target_name = Property(str, lambda self: self._target_name, notify=changed)

            @Property(str, notify=changed)
            def status(self) -> str:
                if not self._target_name:
                    return ""
                if self._busy:
                    state = "解析中…"
                elif self._series is not None:
                    state = "解析完了"
                else:
                    state = "読み込み失敗"
                return f"{state} · {self._target_name}"

            xs = Property("QVariantList", lambda self: self._window.xs, notify=chartChanged)
            ys = Property("QVariantList", lambda self: self._window.ys, notify=chartChanged)
            spikes_x = Property("QVariantList", lambda self: self._window.spikes_x, notify=chartChanged)
            spikes_y = Property("QVariantList", lambda self: self._window.spikes_y, notify=chartChanged)
            window_start = Property(float, lambda self: self._window.start, notify=chartChanged)
            window_end = Property(float, lambda self: self._window.end, notify=chartChanged)
            ymax = Property(float, lambda self: self._window.ymax, notify=chartChanged)
            max_label = Property(str, lambda self: f"{self._window.ymax:.1f} ms", notify=chartChanged)
            start_label = Property(str, lambda self: f"{self._window.start:.2f} 秒", notify=chartChanged)
            end_label = Property(str, lambda self: f"{self._window.end:.2f} 秒", notify=chartChanged)
            has_points = Property(bool, lambda self: bool(self._window.xs), notify=chartChanged)

            @Slot(result="QVariantMap")
            def chartSnapshot(self) -> dict[str, list[float]]:
                # A method result is detached. Indexing a PySide QVariantList
                # property from JS can otherwise re-read the entire sequence.
                window = self._window
                return {
                    "times": window.xs, "values": window.ys,
                    "spikes": window.spikes_x, "spikeValues": window.spikes_y,
                }

            @Slot(QUrl)
            def open_csv(self, url: QUrl) -> None:
                if self._busy:
                    return
                path = url.toLocalFile()
                if not path:
                    self._prepare_load(url.fileName() or "CSV")
                    self._clear_chart()
                    self._finish_load(None, "ローカルのCSVファイルを選んでください")
                    return
                self._start_load(
                    Path(path).name or "CSV",
                    lambda: _read_results(path),
                    save_path=Path(path),
                    save_label=Path(path).stem,
                )

            @Slot()
            def open_sample(self) -> None:
                if not self._busy:
                    self._start_load(_SAMPLE_LABEL, _read_sample)

            @Slot(object, str)
            def load_session(self, result: object, note: str = "") -> None:
                if self._busy or result is None:
                    return
                self._start_load(
                    _session_label(result),
                    lambda: _read_session(result, note),
                    environment=getattr(result, "environment", None),
                )
                self._session_dir = getattr(getattr(result, "paths", None), "directory", None)

            @Slot(object)
            def load_run(self, manifest: object) -> None:
                if self._busy or manifest is None:
                    return
                self._start_load(
                    _manifest_label(manifest),
                    lambda: _read_manifest_run(manifest, root_directory),
                )

            def _prepare_load(
                self, target_name: str, *, save_path: Path | None = None,
                save_label: str = "", environment=None, note: str = "",
            ) -> None:
                self._prompt_token = None
                self._prompt_state = ""
                self._session_dir = None
                self.promptStateChanged.emit()
                self._target_name = target_name
                self._summary = {}
                self._series = None
                self._note = ""
                self._save_path = save_path
                self._save_label = save_label
                self._saved = False
                self._save_error = ""
                self._ai_prompt = ""
                self._environment = environment
                self._environment_checked = environment is not None
                self._note = note
                self._pending_limitation = ""
                self._load_callback = None

            def _clear_chart(self) -> None:
                self._window = ChartWindow(0.0, 1.0, [], [], [], [])
                self.chartChanged.emit()

            def _start_load(
                self, target_name: str, read: Callable[[], _LoadedResults],
                *, save_path: Path | None = None, save_label: str = "",
                environment=None,
            ) -> None:
                self._prepare_load(
                    target_name, save_path=save_path, save_label=save_label,
                    environment=environment,
                )
                self._busy = True
                self.changed.emit()
                self.busyChanged.emit()
                self._clear_chart()
                self._pool.start(_ReadJob(read, self._readDone))

            def load_csv(self, path: str, environment=None, note: str = "") -> bool:
                """Synchronous entry for callers outside QML."""
                if self._busy:
                    return False
                self._prepare_load(
                    Path(path).name or "CSV", save_path=Path(path),
                    save_label=Path(path).stem, environment=environment, note=note,
                )
                try:
                    loaded = _read_results(path)
                except Exception as exc:
                    # Preserve the last point list for synchronous callers.
                    self._finish_load(None, f"読み込めませんでした: {exc}")
                    return False
                self._finish_load(loaded, "")
                return True

            def load_csv_async(
                self, path: str, *, environment_loader: Callable[[], Any] | None = None,
                method_limitation: str = "", note: str = "",
                on_finished: Callable[[bool, str], None] | None = None,
            ) -> bool:
                """Asynchronous CSV load for the capture bridge.

                The read job runs on the worker pool: CSV parsing, analysis and
                the optional environment collection all stay off the GUI
                thread, so stopping a capture never freezes the window.
                ``on_finished(success, error)`` runs on the GUI thread after
                the result (or the error note) is applied.
                """

                if self._busy:
                    return False
                self._prepare_load(
                    Path(path).name or "CSV", save_path=Path(path),
                    save_label=Path(path).stem, note=note,
                )
                self._pending_limitation = method_limitation
                self._load_callback = on_finished
                self._busy = True
                self.changed.emit()
                self.busyChanged.emit()
                self._clear_chart()

                def read() -> tuple[_LoadedResults, Any]:
                    environment = (
                        environment_loader() if environment_loader is not None else None
                    )
                    return _read_results(path), environment

                self._pool.start(_EnvReadJob(read, self._envReadDone))
                return True

            @Slot(object, object, str)
            def _finish_env_load(self, loaded, environment, error_note: str) -> None:
                self._environment = environment
                self._environment_checked = environment is not None
                limitation, self._pending_limitation = self._pending_limitation, ""
                callback, self._load_callback = self._load_callback, None
                if loaded is not None and limitation:
                    limitations = loaded.summary.get("limitations")
                    if isinstance(limitations, list) and limitation not in limitations:
                        limitations.append(limitation)
                self._finish_load(loaded, error_note)
                if callback is not None:
                    try:
                        callback(
                            loaded is not None,
                            "" if loaded is not None else error_note,
                        )
                    except Exception:
                        LOGGER.exception("Results load callback failed")

            @Slot(result=bool)
            def copyAiPrompt(self) -> bool:
                if not self._ai_prompt:
                    return False
                from PySide6.QtGui import QGuiApplication

                clipboard = QGuiApplication.clipboard()
                if clipboard is None:
                    return False
                clipboard.setText(self._ai_prompt)
                return True

            @Slot(QUrl)
            def saveAiPrompt(self, url: QUrl) -> None:
                if not self._ai_prompt or self._prompt_state == "saving":
                    return
                path = url.toLocalFile()
                if not path or Path(path).suffix.lower() not in {".md", ".txt"}:
                    self._prompt_state = "error"
                    self.promptStateChanged.emit()
                    return

                token = self._prompt_token = object()
                prompt, session_dir = self._ai_prompt, self._session_dir
                self._prompt_state = "saving"
                self.promptStateChanged.emit()

                def export() -> None:
                    try:
                        from .automation import write_text_export
                        from .session import default_platform_root, default_session_root

                        protected = [root_directory or default_platform_root(), default_session_root()]
                        if session_dir is not None:
                            protected.append(session_dir)
                        write_text_export(path, prompt, protected_roots=protected)
                    except Exception:
                        self._promptDone.emit(token, "error")
                    else:
                        self._promptDone.emit(token, "saved")

                self._pool.start(export)

            @Slot(object, str)
            def _finish_prompt(self, token, state: str) -> None:
                if token is self._prompt_token:
                    self._prompt_state = state
                    self.promptStateChanged.emit()

            @Slot()
            def save_run(self) -> None:
                if not self.canSaveRun or self._save_path is None:
                    return
                self._saving = True
                self._save_error = ""
                self.changed.emit()
                self._pool.start(_SaveJob(self._save_path, self._save_label, self._saveDone))

            @Slot(object, object)
            def _finish_save(self, manifest: object, error: object) -> None:
                self._saving = False
                if error is not None:
                    self._save_error = f"保存できません: {error}"
                else:
                    self._saved = True
                self.changed.emit()
                if error is None:
                    self.runSaved.emit()

            @Slot(object, str)
            def _finish_load(self, loaded, note: str) -> None:
                if loaded is not None:
                    self._summary, self._series, self._window, self._ai_prompt = loaded
                parts = [part for part in (note, self._note) if part]
                self._note = "\n".join(parts)
                was_busy, self._busy = self._busy, False
                self.changed.emit()
                if loaded is not None:
                    self.chartChanged.emit()
                if was_busy:
                    self.busyChanged.emit()

            def _show_window(self, start: float, end: float) -> None:
                if self._series is not None and (start, end) != (self._window.start, self._window.end):
                    self._window = self._series.window(start, end)
                    self.chartChanged.emit()

            @Slot(float, float)
            def set_window(self, center: float, span: float) -> None:
                if self._series is not None and math.isfinite(center) and math.isfinite(span) and span > 0:
                    self._show_window(*self._series.bounds(center, span))

            @Slot(float)
            def pan_by(self, fraction: float) -> None:
                start, end = self._window.start, self._window.end
                span = end - start
                self.set_window(start + span * (0.5 + fraction), span)

            @Slot(float, float)
            def zoom_at(self, fraction: float, factor: float) -> None:
                if self._series is not None:
                    self._show_window(*self._series.zoom_bounds(
                        self._window.start, self._window.end, fraction, factor
                    ))

            @Slot()
            def reset_window(self) -> None:
                if self._series is not None:
                    self._show_window(*self._series.bounds())

        self._impl = _Bridge()

    @property
    def qobject(self) -> Any:
        return self._impl

    def load_csv(self, path: str, environment=None, note: str = "") -> bool:
        return self._impl.load_csv(path, environment=environment, note=note)

    def load_csv_async(
        self, path: str, *, environment_loader: Callable[[], Any] | None = None,
        method_limitation: str = "", note: str = "",
        on_finished: Callable[[bool, str], None] | None = None,
    ) -> bool:
        return self._impl.load_csv_async(
            path,
            environment_loader=environment_loader,
            method_limitation=method_limitation,
            note=note,
            on_finished=on_finished,
        )

    def load_session(self, result: object, note: str = "") -> None:
        self._impl.load_session(result, note)

    def load_run(self, manifest: object) -> None:
        self._impl.load_run(manifest)

    def save_run(self) -> None:
        self._impl.save_run()

    def wait_for_load(self, timeout_ms: int = 5000) -> None:
        """Wait briefly for a worker read; never block shutdown indefinitely.

        Cooperative cancel is backlog (Astra review): a huge CSV can still
        take up to timeout_ms to close. The job holds the receiver alive,
        so a late finish cannot emit into a destroyed object.
        """
        self._impl._pool.waitForDone(max(0, int(timeout_ms)))


__all__ = ["ResultsBridge"]
