"""End-to-end measurement sessions for capture, persistence, and analysis."""

from __future__ import annotations

import json
import hashlib
import math
import os
import re
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Literal

from .activity import ActivityFilterReport, filter_capture_activity
from .ai_export import AiAnalysisPromptBuilder
from .analysis import AnalysisPipeline, AnalysisResult, trim_capture_edges as _trim_capture_edges
from .automation import CapturePreset
from .artifact_store import FilesystemArtifactStore, RunManifest
from .collector import (
    CaptureArtifact,
    CaptureBackend,
    CaptureError,
    CaptureHandle,
    CaptureRequest,
)
from .clock_sync import ClockAlignment, fit_qpc_utc_alignment
from .csv_reader import CsvReadError, CsvReader
from .diagnostics import BottleneckDiagnostic, BottleneckAnalyzer
from .derived_artifacts import DerivedArtifactService
from .edition import supports_wpr_diagnostics
from .environment import EnvironmentReport, collect_environment
from .etl_analysis import EtlAnalysisOutcome, EtlAnalysisService, skipped_outcome
from .foreground import ForegroundMonitor, ForegroundTimeline
from .etl_analysis_history import trace_processing_version
from .legacy_import import LegacySessionImporter
from .models import CaptureData
from .processes import ProcessCandidate, ProcessIdentity, ProcessProvider
from .reanalysis import ReanalysisResult
from .status_reader import StatusReadError, StatusReader
from .visualization import FrameTimeView, build_frame_time_view
from .etw_correlation import (
    CorrelationReport,
    EtwExtractionResult,
    EtwNormalizationQuality,
    EtwNormalizer,
    TraceProcessingAdapter,
    correlate_stutter_candidates,
    iter_normalized_records,
    source_categories_from_files,
)
from .wpr_collector import (
    WprCaptureHandle,
    WprCaptureQuality,
    WprMemoryCollector,
    WprRecoveryOutcome,
)


_MAX_PERSISTED_STUTTER_CANDIDATES = 1000

SessionState = Literal[
    "ready",
    "capturing",
    "stopping",
    "analyzing",
    "completed",
    "failed",
]


def default_session_root() -> Path:
    """Return a writable default location for captured sessions."""

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PerfLens" / "sessions"
    else:
        data_home = os.environ.get("XDG_DATA_HOME")
        base = Path(data_home).expanduser() if data_home else Path.home() / ".local" / "share"
        target = base / "PerfLens" / "sessions"
        # Older development builds wrote to ./sessions. Keep reading that
        # directory when the new default has not been created yet, so moving
        # to the XDG location does not make existing history appear lost.
        if not data_home and not target.exists():
            legacy = Path("sessions")
            if legacy.is_dir():
                return legacy
        return target
    return Path("sessions")


def default_platform_root() -> Path:
    """Return the separate local root for Run/Artifact platform storage."""

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PerfLens" / "platform"
    else:
        data_home = os.environ.get("XDG_DATA_HOME")
        base = Path(data_home).expanduser() if data_home else Path.home() / ".local" / "share"
        target = base / "PerfLens" / "platform"
        if not data_home and not target.exists():
            legacy = Path("platform")
            if legacy.is_dir():
                return legacy
        return target
    return Path("platform")


class SessionError(RuntimeError):
    """Raised when a measurement session cannot reach a valid result."""


@dataclass(frozen=True, slots=True)
class SessionPaths:
    """Files belonging to one immutable measurement session."""

    session_id: str
    directory: Path
    manifest_path: Path
    status_path: Path
    capture_path: Path
    analysis_path: Path
    ai_prompt_path: Path
    wpr_etl_path: Path
    etw_raw_directory: Path
    etw_normalized_path: Path
    stutter_candidates_path: Path
    clock_sync_path: Path
    wpr_quality_path: Path
    wpr_recovery_path: Path
    foreground_timeline_path: Path


@dataclass(slots=True)
class SessionHandle:
    """Live session state returned after the collector has started."""

    paths: SessionPaths
    request: CaptureRequest
    collector_handle: CaptureHandle
    started_at: datetime
    state: SessionState = "capturing"
    wpr_handle: WprCaptureHandle | None = None
    wpr_start_error: str | None = None
    wpr_stop_error: str | None = None
    wpr_quality: WprCaptureQuality | None = None
    wpr_recovery_outcomes: tuple[WprRecoveryOutcome, ...] = ()
    wpr_stopped: bool = False
    clock_alignment: ClockAlignment | None = None
    etw_normalization_quality: EtwNormalizationQuality | None = None
    etw_correlation: CorrelationReport | None = None
    etw_extraction_result: EtwExtractionResult | None = None
    window_title: str | None = None
    foreground_monitor: ForegroundMonitor | None = None
    foreground_timeline: ForegroundTimeline | None = None


@dataclass(frozen=True, slots=True)
class SessionResult:
    """Capture and derived analysis produced after a successful stop."""

    paths: SessionPaths
    artifact: CaptureArtifact
    capture: CaptureData
    analysis: AnalysisResult
    diagnostic: BottleneckDiagnostic
    warnings: tuple[str, ...] = ()
    platform_manifest: RunManifest | None = None
    frame_time_view: FrameTimeView | None = None
    platform_reanalysis: ReanalysisResult | None = None
    wpr_quality: WprCaptureQuality | None = None
    etw_correlation: CorrelationReport | None = None
    etw_normalization_quality: EtwNormalizationQuality | None = None
    etw_extraction_result: EtwExtractionResult | None = None
    etl_analysis: EtlAnalysisOutcome | None = None
    environment: EnvironmentReport | None = None
    activity_filter: ActivityFilterReport | None = None


class SessionStore:
    """Create and atomically update session files below one directory."""

    def __init__(self, root_directory: str | Path | None) -> None:
        try:
            root = Path(root_directory or default_session_root()).expanduser().resolve()
            root.mkdir(parents=True, exist_ok=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise SessionError(f"セッション保存先を準備できません: {root_directory!s}: {exc}") from exc
        if not root.is_dir():
            raise SessionError(f"セッション保存先がディレクトリではありません: {root}")
        self.root_directory = root

    def create(self, identity: ProcessIdentity) -> SessionPaths:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", identity.name).strip("._-")[:48]
        safe_name = safe_name or "process"
        for _ in range(10):
            session_id = f"{timestamp}_{safe_name}_{uuid.uuid4().hex[:8]}"
            directory = self.root_directory / session_id
            try:
                directory.mkdir()
            except FileExistsError:
                continue
            except OSError as exc:
                raise SessionError(f"セッションディレクトリを作成できません: {directory}: {exc}") from exc
            return SessionPaths(
                session_id=session_id,
                directory=directory,
                manifest_path=directory / "manifest.json",
                status_path=directory / "status.json",
                capture_path=directory / "capture.csv",
                analysis_path=directory / "analysis.json",
                ai_prompt_path=directory / "ai_analysis_prompt.md",
                wpr_etl_path=directory / "wpr.etl",
                etw_raw_directory=directory / "etw_raw",
                etw_normalized_path=directory / "etw_normalized.jsonl",
                stutter_candidates_path=directory / "stutter_candidates.json",
                clock_sync_path=directory / "clock_sync.json",
                wpr_quality_path=directory / "wpr_quality.json",
                wpr_recovery_path=directory / "wpr_recovery.json",
                foreground_timeline_path=directory / "foreground_timeline.json",
            )
        raise SessionError("一意なセッションIDを作成できません")

    def write_json(self, path: Path, value: dict[str, Any]) -> None:
        """Write JSON beside its final path, then replace it atomically."""

        resolved = path.resolve()
        if not resolved.is_relative_to(self.root_directory):
            raise SessionError(f"セッション外への書き込みは禁止されています: {path}")
        if not resolved.parent.is_relative_to(self.root_directory):
            raise SessionError(f"セッション外への書き込みは禁止されています: {path}")
        temporary = resolved.with_name(f".{resolved.name}.{uuid.uuid4().hex}.tmp")
        try:
            encoded = json.dumps(
                value,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
                default=_json_default,
            )
            with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, resolved)
        except (OSError, TypeError, ValueError) as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise SessionError(f"セッションJSONを書き込めません: {resolved}: {exc}") from exc

    def write_text(self, path: Path, value: str) -> None:
        """Write UTF-8 text beside its final path, then replace it atomically."""

        resolved = path.resolve()
        if not resolved.is_relative_to(self.root_directory):
            raise SessionError(f"セッション外への書き込みは禁止されています: {path}")
        if not resolved.parent.is_relative_to(self.root_directory):
            raise SessionError(f"セッション外への書き込みは禁止されています: {path}")
        if not isinstance(value, str):
            raise TypeError("セッションテキストは文字列である必要があります")
        temporary = resolved.with_name(f".{resolved.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(value)
                if not value.endswith("\n"):
                    stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, resolved)
        except (OSError, TypeError, ValueError) as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise SessionError(f"セッションテキストを書き込めません: {resolved}: {exc}") from exc


def trim_capture_edges(capture: CaptureData, seconds: float) -> CaptureData:
    try:
        return _trim_capture_edges(capture, seconds)
    except ValueError as exc:
        raise SessionError(str(exc)) from exc


class SessionOrchestrator:
    """Coordinate process validation, capture, and post-capture analysis."""

    def __init__(
        self,
        session_root: str | Path | None,
        process_provider: ProcessProvider,
        collector: CaptureBackend,
        *,
        csv_reader: CsvReader | None = None,
        analysis_pipeline: AnalysisPipeline | None = None,
        bottleneck_analyzer: BottleneckAnalyzer | None = None,
        ai_prompt_builder: AiAnalysisPromptBuilder | None = None,
        status_reader: StatusReader | None = None,
        platform_store: FilesystemArtifactStore | None = None,
        capture_preset: CapturePreset | None = None,
        wpr_collector: WprMemoryCollector | None = None,
        etw_adapter: TraceProcessingAdapter | None = None,
        etw_normalizer: EtwNormalizer | None = None,
        etl_analysis_service: EtlAnalysisService | None = None,
        foreground_monitor_factory: Callable[[int], ForegroundMonitor] | None = None,
    ) -> None:
        self.store = SessionStore(session_root)
        self.process_provider = process_provider
        self.collector = collector
        self._reuse_analysis = csv_reader is None and analysis_pipeline is None
        self.csv_reader = csv_reader or CsvReader(allow_truncated_final_row=True)
        self.analysis_pipeline = analysis_pipeline or AnalysisPipeline()
        self.bottleneck_analyzer = bottleneck_analyzer or BottleneckAnalyzer()
        self.ai_prompt_builder = ai_prompt_builder or AiAnalysisPromptBuilder()
        self.status_reader = status_reader or StatusReader(self.store.root_directory)
        self.platform_store = platform_store
        if capture_preset is not None and not isinstance(capture_preset, CapturePreset):
            raise TypeError("capture_presetはCapturePresetまたはNoneである必要があります")
        self.capture_preset = capture_preset or CapturePreset("standard", "軽量（PresentMon）")
        self.wpr_collector = wpr_collector or WprMemoryCollector(recovery_root=self.store.root_directory)
        self.etw_adapter = etw_adapter or TraceProcessingAdapter()
        self.etw_normalizer = etw_normalizer or EtwNormalizer()
        self.etl_analysis_service = etl_analysis_service
        self.foreground_monitor_factory = foreground_monitor_factory or (lambda pid: ForegroundMonitor(pid))
        self._active: SessionHandle | None = None

    @property
    def active_session(self) -> SessionHandle | None:
        return self._active

    def start_candidate(
        self,
        candidate: ProcessCandidate,
        *,
        frame_generation: str = "unknown",
        window_title: str | None = None,
        edge_trim_seconds: float = 0.0,
    ) -> SessionHandle:
        if window_title is None:
            window_title = candidate.window_title
        return self.start(
            candidate.identity,
            frame_generation=frame_generation,
            window_title=window_title,
            edge_trim_seconds=edge_trim_seconds,
        )

    def start(
        self,
        identity: ProcessIdentity,
        *,
        frame_generation: str = "unknown",
        window_title: str | None = None,
        edge_trim_seconds: float = 0.0,
    ) -> SessionHandle:
        if self._active is not None:
            raise SessionError("すでに計測中のセッションがあります")
        if not isinstance(identity, ProcessIdentity):
            raise SessionError("対象プロセスのidentityが不正です")
        if not isinstance(frame_generation, str) or frame_generation not in {"on", "off", "unknown"}:
            raise SessionError("frame_generationはon/off/unknownである必要があります")
        if (
            isinstance(edge_trim_seconds, bool)
            or not isinstance(edge_trim_seconds, (int, float))
            or not math.isfinite(edge_trim_seconds)
            or edge_trim_seconds < 0
            or edge_trim_seconds > 600
        ):
            raise SessionError("edge_trim_secondsは0〜600の有限値である必要があります")
        if (
            self.capture_preset.diagnostics_mode == "stutter_light"
            and not supports_wpr_diagnostics()
        ):
            raise SessionError("WPR診断は製品版では利用できません")
        if window_title is not None:
            # A window title is display-only metadata; never fail a capture
            # because of it.  Normalize empties away and truncate long titles.
            if not isinstance(window_title, str):
                raise SessionError("window_titleは文字列またはNoneである必要があります")
            collapsed = " ".join(window_title.split())
            window_title = collapsed[:512] or None
        try:
            valid = self.process_provider.validate_identity(identity)
        except Exception as exc:
            raise SessionError(f"対象プロセスを再確認できません: {exc}") from exc
        if not valid:
            raise SessionError(
                "選択したプロセスを再確認できません。終了、PID再利用、または権限不足の可能性があります"
            )

        paths = self.store.create(identity)
        recovery_outcomes = _wpr_recovery_outcomes(self.wpr_collector)
        request = CaptureRequest(
            identity,
            paths.capture_path,
            v2_metrics=self.capture_preset.v2_metrics,
            terminate_on_process_exit=self.capture_preset.terminate_on_process_exit,
            session_name=paths.session_id,
            preset_id=self.capture_preset.preset_id,
            preset_label=self.capture_preset.label,
            diagnostics_mode=self.capture_preset.diagnostics_mode,
            live_stutter_detection=True,
            frame_generation=frame_generation,
            edge_trim_seconds=float(edge_trim_seconds),
        )
        created_at = datetime.now(timezone.utc)
        try:
            self._write_manifest(
                paths, identity, request, "ready", created_at, created_at,
                window_title=window_title,
                wpr_recovery_outcomes=recovery_outcomes,
            )
            self._write_status(
                paths, identity, "ready", created_at, created_at,
                window_title=window_title,
                wpr_recovery_outcomes=recovery_outcomes,
            )
        except Exception as exc:
            failed_at = datetime.now(timezone.utc)
            try:
                self._write_manifest(
                    paths, identity, request, "failed", created_at, failed_at,
                    window_title=window_title,
                    wpr_recovery_outcomes=recovery_outcomes,
                )
                self._write_status(
                    paths, identity, "failed", created_at, failed_at, exc,
                    window_title=window_title,
                    wpr_recovery_outcomes=recovery_outcomes,
                )
            except Exception:
                pass
            if isinstance(exc, SessionError):
                raise
            raise SessionError(f"計測状態を初期化できません: {exc}") from exc

        wpr_handle: WprCaptureHandle | None = None
        wpr_start_error: str | None = None
        if self.capture_preset.diagnostics_mode == "stutter_light":
            try:
                wpr_handle = self.wpr_collector.start(
                    paths.session_id,
                    cleanup_etl_path=paths.directory / "wpr_aborted.etl",
                    ownership_record_path=paths.wpr_recovery_path,
                )
            except Exception as exc:
                # WPR is an optional diagnostic source. Preserve the established
                # PresentMon capture even when its platform adapter fails.
                wpr_start_error = f"WPRを開始できません: {type(exc).__name__}"
            recovery_outcomes = _wpr_recovery_outcomes(self.wpr_collector)
        try:
            # The session files may take time to create on a slow disk. Check
            # immediately before launching PresentMon as well as at selection
            # time so a reused PID is not sent to the collector.
            try:
                valid_before_capture = self.process_provider.validate_identity(identity)
            except Exception as exc:
                raise SessionError(f"計測開始前に対象プロセスを再確認できません: {exc}") from exc
            if not valid_before_capture:
                raise SessionError("計測開始前に対象プロセスが変わりました")
            collector_handle = self.collector.start(request)
            if not isinstance(collector_handle, CaptureHandle):
                raise CaptureError("collectorが無効なCaptureHandleを返しました")
        except Exception as exc:
            failed_wpr_quality, failed_wpr_error = self._stop_wpr(paths, wpr_handle, recovery_outcomes)
            failed_at = datetime.now(timezone.utc)
            self._write_manifest(
                paths, identity, request, "failed", created_at, failed_at,
                window_title=window_title,
                wpr_handle=wpr_handle, wpr_quality=failed_wpr_quality,
                wpr_start_error=wpr_start_error, wpr_stop_error=failed_wpr_error,
                wpr_recovery_outcomes=recovery_outcomes,
            )
            self._write_status(
                paths, identity, "failed", created_at, failed_at, exc,
                window_title=window_title,
                wpr_handle=wpr_handle, wpr_quality=failed_wpr_quality,
                wpr_start_error=wpr_start_error, wpr_stop_error=failed_wpr_error,
                wpr_recovery_outcomes=recovery_outcomes,
            )
            if isinstance(exc, SessionError):
                raise
            raise SessionError(f"PresentMonを起動できません: {exc}") from exc

        started_at = getattr(collector_handle, "started_at", datetime.now(timezone.utc))
        foreground_monitor: ForegroundMonitor | None = None
        try:
            monitor = self.foreground_monitor_factory(identity.pid)
            if monitor is not None:
                monitor.start()
                foreground_monitor = monitor
        except Exception:
            # Foreground monitoring is optional evidence; never fail a capture.
            foreground_monitor = None
        handle = SessionHandle(
            paths, request, collector_handle, started_at,
            wpr_handle=wpr_handle, wpr_start_error=wpr_start_error,
            wpr_recovery_outcomes=recovery_outcomes,
            window_title=window_title,
            foreground_monitor=foreground_monitor,
        )
        self._active = handle
        try:
            self._write_manifest(
                paths, identity, request, "capturing", created_at, started_at,
                window_title=window_title,
                wpr_handle=wpr_handle, wpr_start_error=wpr_start_error,
                wpr_recovery_outcomes=recovery_outcomes,
            )
            self._write_status(
                paths, identity, "capturing", created_at, started_at,
                window_title=window_title,
                wpr_handle=wpr_handle, wpr_start_error=wpr_start_error,
                wpr_recovery_outcomes=recovery_outcomes,
            )
        except (SessionError, OSError, ValueError, TypeError) as exc:
            self._active = None
            try:
                self.collector.stop(collector_handle, timeout_seconds=1.0)
            except Exception:
                pass
            self._stop_foreground_monitor(handle)
            failed_wpr_quality, failed_wpr_error = self._stop_wpr(paths, wpr_handle, recovery_outcomes)
            failed_at = datetime.now(timezone.utc)
            try:
                self._write_manifest(
                    paths, identity, request, "failed", created_at, failed_at,
                    window_title=window_title,
                    wpr_handle=wpr_handle, wpr_quality=failed_wpr_quality,
                    wpr_start_error=wpr_start_error, wpr_stop_error=failed_wpr_error,
                    wpr_recovery_outcomes=recovery_outcomes,
                )
                self._write_status(
                    paths, identity, "failed", created_at, failed_at, exc,
                    window_title=window_title,
                    wpr_handle=wpr_handle, wpr_quality=failed_wpr_quality,
                    wpr_start_error=wpr_start_error, wpr_stop_error=failed_wpr_error,
                    wpr_recovery_outcomes=recovery_outcomes,
                )
            except Exception:
                # Preserve the original startup error; the best-effort cleanup
                # above is more important than masking it with a disk error.
                pass
            raise SessionError(f"計測状態を保存できないため、計測を開始できません: {exc}") from exc
        return handle

    def stop(self, handle: SessionHandle, *, timeout_seconds: float = 10.0) -> SessionResult:
        if self._active is not handle:
            raise SessionError("有効なセッションではありません")
        if handle.state != "capturing":
            raise SessionError(f"セッションは停止できない状態です: {handle.state}")
        handle.state = "stopping"
        artifact: CaptureArtifact | None = None
        try:
            stopping_status_error: Exception | None = None
            try:
                self._write_status(
                    handle.paths,
                    handle.request.process_identity,
                    "stopping",
                    handle.started_at,
                    datetime.now(timezone.utc),
                    window_title=handle.window_title,
                    wpr_handle=handle.wpr_handle,
                    wpr_quality=handle.wpr_quality,
                    wpr_start_error=handle.wpr_start_error,
                    wpr_stop_error=handle.wpr_stop_error,
                    wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
                )
            except Exception as exc:
                # A status-file failure must not leave the owned ETW collectors
                # running after the UI has dropped this session handle.
                stopping_status_error = exc
            collector_stop_error: Exception | None = None
            try:
                artifact = self.collector.stop(handle.collector_handle, timeout_seconds)
            except Exception as exc:
                collector_stop_error = exc
            finally:
                self._stop_foreground_monitor(handle)
                if handle.foreground_timeline is not None:
                    try:
                        self.store.write_json(
                            handle.paths.foreground_timeline_path,
                            handle.foreground_timeline.to_json(),
                        )
                    except Exception:
                        # The timeline is optional evidence; analysis can still
                        # proceed with telemetry-only detection.
                        pass
                handle.wpr_quality, handle.wpr_stop_error = self._stop_wpr(
                    handle.paths, handle.wpr_handle, handle.wpr_recovery_outcomes,
                )
                handle.wpr_stopped = handle.wpr_handle is not None
            if collector_stop_error is not None:
                secondary_errors = []
                if stopping_status_error is not None:
                    secondary_errors.append(f"stopping状態の保存失敗: {stopping_status_error}")
                if handle.wpr_stop_error is not None:
                    secondary_errors.append(f"WPR停止失敗: {handle.wpr_stop_error}")
                suffix = f"（{'; '.join(secondary_errors)}）" if secondary_errors else ""
                raise SessionError(
                    f"PresentMon停止に失敗しました: {collector_stop_error}{suffix}"
                ) from collector_stop_error
            if stopping_status_error is not None:
                raise SessionError(
                    f"計測停止前の状態を保存できませんでした: {stopping_status_error}"
                ) from stopping_status_error
            self._validate_artifact(artifact)
            raw_digest = self._persist_live_metadata(handle, artifact)
            try:
                self._process_etw(handle, artifact)
            except Exception as exc:
                status = f"post_capture_failure:{type(exc).__name__}"
                handle.etw_extraction_result = EtwExtractionResult(status, None, None, None)
                handle.etw_normalization_quality = EtwNormalizationQuality(
                    status, (), ("cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"), 0, 0,
                )
                if handle.clock_alignment is not None:
                    handle.etw_correlation = correlate_stutter_candidates(
                        artifact.stutter_candidates, (), handle.clock_alignment,
                        source_status=status,
                        capture_start_utc_ns=self._etw_capture_bounds(handle)[0],
                        capture_stop_utc_ns=self._etw_capture_bounds(handle)[1],
                    )
            handle.state = "analyzing"
            self._write_status(
                handle.paths,
                handle.request.process_identity,
                "analyzing",
                handle.started_at,
                datetime.now(timezone.utc),
                window_title=handle.window_title,
                artifact=artifact,
                wpr_handle=handle.wpr_handle,
                wpr_quality=handle.wpr_quality,
                wpr_start_error=handle.wpr_start_error,
                wpr_stop_error=handle.wpr_stop_error,
                wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
            )
            status_values = self._read_status_values(handle.paths)
            capture = self._read_capture(
                handle.paths,
                artifact,
                expected_process_id=handle.request.process_identity.pid,
            )
            trim_seconds = float(handle.request.edge_trim_seconds or 0.0)
            trim_note = ""
            if trim_seconds > 0:
                capture = trim_capture_edges(capture, trim_seconds)
                trim_note = f"前後{trim_seconds:g}秒を計測対象から除外しました。"
            activity_report: ActivityFilterReport | None = None
            activity_error: Exception | None = None
            first_sample_qpc = (
                artifact.live_quality.first_sample_qpc
                if artifact.live_quality is not None
                else None
            )
            foreground_mapping_missing = (
                handle.foreground_timeline is not None
                and handle.foreground_timeline.supported
                and artifact.live_quality is not None
                and any(item.state == "background" for item in handle.foreground_timeline.intervals)
                and (
                    first_sample_qpc is None
                    or artifact.qpc_frequency is None
                    or artifact.qpc_frequency <= 0
                )
            )
            try:
                activity = filter_capture_activity(
                    capture,
                    foreground_timeline=handle.foreground_timeline,
                    first_frame_qpc=first_sample_qpc,
                    qpc_frequency=artifact.qpc_frequency,
                )
            except Exception as exc:
                activity_error = exc
            else:
                capture = activity.capture
                activity_report = activity.report
            analysis = self.analysis_pipeline.run(capture)
            diagnostic = self.bottleneck_analyzer.analyze(capture, analysis)
            warnings = _artifact_warnings(artifact) + _diagnostic_warnings(
                handle.wpr_quality, handle.wpr_start_error, handle.wpr_stop_error,
                handle.etw_normalization_quality, handle.wpr_recovery_outcomes,
            )
            if trim_note:
                warnings = warnings + (trim_note,)
            if activity_report is not None and activity_report.note:
                warnings = warnings + (activity_report.note,)
            if activity_error is not None:
                warnings = warnings + (
                    f"待機・背景フレームの自動除外を適用できませんでした（{type(activity_error).__name__}）。",
                )
            if foreground_mapping_missing:
                warnings = warnings + (
                    "前面状態の記録をフレーム時刻に対応付けできなかったため、"
                    "前面状態による除外は行っていません。",
                )
            environment: EnvironmentReport | None = None
            try:
                environment = collect_environment(
                    identity=handle.request.process_identity,
                    session_root=handle.paths.directory,
                    cpu_busy_percent=analysis.summary.cpu_busy_average_percent,
                )
            except Exception as exc:
                warnings = warnings + (
                    f"環境チェックを実行できませんでした（{type(exc).__name__}）。",
                )
            if environment is not None:
                try:
                    self.store.write_text(
                        handle.paths.directory / "environment.json",
                        json.dumps(environment.to_payload(), ensure_ascii=False, indent=2),
                    )
                except Exception as exc:
                    warnings = warnings + (
                        f"環境チェックの結果を保存できませんでした（{type(exc).__name__}）。",
                    )
                status_values = dict(status_values or {})
                status_values["environment"] = environment.to_payload()
            # Keep the local diagnosis durable before the optional manual-AI
            # handoff. A prompt formatting or disk error must not erase the
            # result that PerfLens itself already computed, so warnings gain a
            # note and the session still completes.
            try:
                ai_prompt = self.ai_prompt_builder.build(
                    capture,
                    analysis,
                    diagnostic,
                    session_id=handle.paths.session_id,
                    process_name=handle.request.process_identity.name,
                    pid=handle.request.process_identity.pid,
                    artifact=artifact,
                    status_values=status_values,
                )
            except Exception as exc:
                warnings = warnings + (
                    "AI詳細分析文を作成できませんでした。解析結果とCSVは保存されています"
                    f"（{type(exc).__name__}）。",
                )
            else:
                try:
                    self.store.write_text(handle.paths.ai_prompt_path, ai_prompt)
                except Exception as exc:
                    warnings = warnings + (
                        "AI詳細分析文を保存できませんでした。解析結果とCSVは保存されています"
                        f"（{type(exc).__name__}）。",
                    )
            self.store.write_json(
                handle.paths.analysis_path,
                {
                    "schema_version": 1,
                    "ai_prompt_path": handle.paths.ai_prompt_path.name,
                    "capture": _artifact_json(artifact),
                    "column_mapping": asdict(capture.columns),
                    "ingestion_quality": asdict(capture.quality),
                    "analysis_metadata": analysis.metadata,
                    "warnings": list(warnings),
                    "summary": asdict(analysis.summary),
                    "stutter_candidates": [
                        asdict(item) for item in analysis.stutter_candidates[:_MAX_PERSISTED_STUTTER_CANDIDATES]
                    ],
                    "stutter_candidates_omitted": max(
                        0, len(analysis.stutter_candidates) - _MAX_PERSISTED_STUTTER_CANDIDATES
                    ),
                    "live_stutter_candidates": [
                        asdict(item) for item in artifact.stutter_candidates[:_MAX_PERSISTED_STUTTER_CANDIDATES]
                    ],
                    "live_stutter_candidates_omitted": max(
                        0, len(artifact.stutter_candidates) - _MAX_PERSISTED_STUTTER_CANDIDATES
                    ),
                    "live_capture_quality": asdict(artifact.live_quality) if artifact.live_quality else None,
                    "clock_sync_path": handle.paths.clock_sync_path.name,
                    "stutter_candidates_path": handle.paths.stutter_candidates_path.name,
                    "foreground_timeline_path": (
                        handle.paths.foreground_timeline_path.name
                        if handle.paths.foreground_timeline_path.is_file() else None
                    ),
                    "activity_filter": activity_report.to_json() if activity_report is not None else None,
                    "wpr_quality": _wpr_quality_json(
                        handle.wpr_quality, handle.wpr_handle, handle.wpr_start_error,
                        handle.wpr_stop_error, handle.wpr_recovery_outcomes,
                    ),
                    "etw_normalization": asdict(handle.etw_normalization_quality) if handle.etw_normalization_quality else None,
                    "etw_extraction": asdict(handle.etw_extraction_result) if handle.etw_extraction_result else None,
                    "etw_correlation": asdict(handle.etw_correlation) if handle.etw_correlation else None,
                    "missing_telemetry": list(analysis.missing_telemetry),
                    "diagnostic": asdict(diagnostic),
                    "environment": environment.to_payload() if environment is not None else None,
                },
            )
            handle.state = "completed"
            completed_at = datetime.now(timezone.utc)
            self._write_manifest(
                handle.paths,
                handle.request.process_identity,
                handle.request,
                "completed",
                handle.started_at,
                completed_at,
                window_title=handle.window_title,
                artifact=artifact,
                wpr_handle=handle.wpr_handle,
                wpr_quality=handle.wpr_quality,
                wpr_start_error=handle.wpr_start_error,
                wpr_stop_error=handle.wpr_stop_error,
                wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
                activity_filter=activity_report,
            )
            self._write_status(
                handle.paths,
                handle.request.process_identity,
                "completed",
                handle.started_at,
                completed_at,
                window_title=handle.window_title,
                artifact=artifact,
                wpr_handle=handle.wpr_handle,
                wpr_quality=handle.wpr_quality,
                wpr_start_error=handle.wpr_start_error,
                wpr_stop_error=handle.wpr_stop_error,
                wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
            )
            platform_manifest: RunManifest | None = None
            frame_time_view: FrameTimeView | None = None
            platform_reanalysis: ReanalysisResult | None = None
            etl_analysis: EtlAnalysisOutcome | None = None
            if self.platform_store is not None:
                try:
                    imported = LegacySessionImporter(self.platform_store).import_session(
                        handle.paths.directory
                    )
                    derived = DerivedArtifactService(self.platform_store)
                    if self._reuse_analysis and raw_digest:
                        persisted = derived.persist_capture(imported, capture, analysis, raw_digest)
                    else:
                        persisted = derived.persist(imported.run.run_id)
                    platform_manifest = persisted.manifest
                    platform_reanalysis = persisted.reanalysis
                    wpr_artifacts = tuple(
                        item for item in persisted.manifest.artifacts
                        if item.role == "raw_capture"
                        and item.source == "wpr"
                        and item.content_type == "application/x-etl"
                    )
                    source_etl = wpr_artifacts[0] if len(wpr_artifacts) == 1 else None
                    extraction = handle.etw_extraction_result
                    if source_etl is None:
                        etl_analysis = skipped_outcome(
                            "unavailable", "source_etl_unavailable", run_id=imported.run.run_id
                        )
                    elif extraction is None or extraction.status != "extracted":
                        extraction_status = extraction.status if extraction is not None else "extractor_unavailable"
                        extraction_reason = {
                            "platform_unavailable": "extractor_platform_unavailable",
                            "extractor_unavailable": "extractor_unavailable",
                            "etl_too_large": "etl_size_limit",
                            "skipped_resource_limit": "extractor_resource_limit",
                            "output_limit_exceeded": "extractor_output_limit",
                            "timeout": "extractor_timeout",
                        }.get(extraction_status, "extractor_failed")
                        extraction_outcome_status = (
                            "unavailable" if extraction_status in {
                                "platform_unavailable", "extractor_unavailable"
                            } else "resource_rejected" if extraction_status in {
                                "etl_too_large", "skipped_resource_limit", "output_limit_exceeded"
                            } else "failed"
                        )
                        etl_analysis = skipped_outcome(
                            extraction_outcome_status,
                            extraction_reason,
                            source_etl.artifact_id,
                            source_etl.sha256,
                            run_id=imported.run.run_id,
                        )
                    else:
                        try:
                            service = self.etl_analysis_service or EtlAnalysisService(self.platform_store)
                            etl_analysis = service.analyze_export(
                                imported.run.run_id,
                                source_etl,
                                handle.paths.etw_raw_directory,
                                trace_processing_version=trace_processing_version(handle.paths.etw_raw_directory),
                                wpr_profile=handle.wpr_quality.profile if handle.wpr_quality else None,
                                # Memory-mode WPR is circular; event endpoints do not
                                # establish a continuous retained interval.
                                trace_coverage_status="unknown",
                                trace_loss_status=self._etw_loss_status(handle.wpr_quality),
                            )
                        except Exception:
                            etl_analysis = skipped_outcome(
                                "failed",
                                "analysis_failed",
                                source_etl.artifact_id,
                                source_etl.sha256,
                                run_id=imported.run.run_id,
                            )
                        if etl_analysis.manifest is not None:
                            platform_manifest = etl_analysis.manifest
                    if persisted.reanalysis is not None:
                        try:
                            frame_time_view = build_frame_time_view(
                                persisted.manifest,
                                persisted.reanalysis.dataset,
                                persisted.reanalysis.report,
                            )
                        except Exception as exc:
                            warnings = warnings + (
                                f"Platform Artifact連携に失敗しました: {type(exc).__name__}",
                            )
                except Exception as exc:
                    warnings = warnings + (
                        f"Platform Artifact連携に失敗しました: {type(exc).__name__}",
                    )
            return SessionResult(
                handle.paths,
                artifact,
                capture,
                analysis,
                diagnostic,
                warnings,
                platform_manifest,
                frame_time_view,
                platform_reanalysis,
                handle.wpr_quality,
                handle.etw_correlation,
                handle.etw_normalization_quality,
                handle.etw_extraction_result,
                etl_analysis,
                environment=environment,
                activity_filter=activity_report,
            )
        except Exception as exc:
            handle.state = "failed"
            failed_at = datetime.now(timezone.utc)
            failed_artifact = artifact if isinstance(artifact, CaptureArtifact) else None
            manifest_error: Exception | None = None
            status_error: Exception | None = None
            try:
                self._write_manifest(
                    handle.paths,
                    handle.request.process_identity,
                    handle.request,
                    "failed",
                    handle.started_at,
                    failed_at,
                    artifact=failed_artifact,
                    window_title=handle.window_title,
                    wpr_handle=handle.wpr_handle,
                    wpr_quality=handle.wpr_quality,
                    wpr_start_error=handle.wpr_start_error,
                    wpr_stop_error=handle.wpr_stop_error,
                    wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
                )
            except Exception as write_error:
                manifest_error = write_error
            try:
                self._write_status(
                    handle.paths,
                    handle.request.process_identity,
                    "failed",
                    handle.started_at,
                    failed_at,
                    exc,
                    artifact=failed_artifact,
                    window_title=handle.window_title,
                    wpr_handle=handle.wpr_handle,
                    wpr_quality=handle.wpr_quality,
                    wpr_start_error=handle.wpr_start_error,
                    wpr_stop_error=handle.wpr_stop_error,
                    wpr_recovery_outcomes=handle.wpr_recovery_outcomes,
                )
            except Exception as write_error:
                status_error = write_error
            if manifest_error is not None or status_error is not None:
                state_errors = []
                if manifest_error is not None:
                    state_errors.append(f"manifest: {manifest_error}")
                if status_error is not None:
                    state_errors.append(f"status: {status_error}")
                raise SessionError(
                    f"計測失敗状態を保存できません: {'; '.join(state_errors)}（元の原因: {exc}）"
                ) from exc
            if isinstance(exc, SessionError):
                raise
            raise SessionError(f"計測結果を解析できません: {exc}") from exc
        finally:
            self._active = None

    def _stop_foreground_monitor(self, handle: SessionHandle) -> ForegroundTimeline | None:
        monitor = handle.foreground_monitor
        if monitor is None:
            return handle.foreground_timeline
        handle.foreground_monitor = None
        try:
            timeline = monitor.stop()
        except Exception as exc:
            timeline = ForegroundTimeline(
                target_pid=handle.request.process_identity.pid,
                supported=False,
                reason="monitor_stop_failed",
                error=f"{type(exc).__name__}: {exc}"[:512],
            )
        if isinstance(timeline, ForegroundTimeline):
            handle.foreground_timeline = timeline
        return handle.foreground_timeline

    def _stop_wpr(
        self,
        paths: SessionPaths,
        wpr_handle: WprCaptureHandle | None,
        recovery_outcomes: tuple[WprRecoveryOutcome, ...] = (),
    ) -> tuple[WprCaptureQuality | None, str | None]:
        if wpr_handle is None:
            return None, None
        try:
            quality = self.wpr_collector.stop(wpr_handle, paths.wpr_etl_path)
        except Exception as exc:
            return None, f"WPR停止処理で例外が発生しました: {type(exc).__name__}"
        try:
            self.store.write_json(
                paths.wpr_quality_path,
                _wpr_quality_json(quality, wpr_handle, None, recovery_outcomes=recovery_outcomes),
            )
        except Exception:
            # The same bounded facts are also written into the session manifest.
            pass
        return quality, None

    def _persist_live_metadata(self, handle: SessionHandle, artifact: CaptureArtifact) -> str | None:
        capture_sha256, capture_size = _file_digest(handle.paths.capture_path)
        if handle.request.diagnostics_mode == "stutter_light" and handle.wpr_handle is None:
            try:
                self.store.write_json(
                    handle.paths.wpr_quality_path,
                    _wpr_quality_json(
                        None, None, handle.wpr_start_error,
                        recovery_outcomes=handle.wpr_recovery_outcomes,
                    ) or {
                        "status": "wpr_unavailable", "started": False,
                    },
                )
            except SessionError:
                pass
        wpr_anchors = list(handle.wpr_handle.clock_anchors if handle.wpr_handle else ())
        if handle.wpr_quality is not None:
            wpr_anchors.extend(handle.wpr_quality.clock_anchors)
        anchors = list(artifact.clock_anchors) + wpr_anchors
        frequencies = {
            value for value in (
                artifact.qpc_frequency,
                handle.wpr_handle.qpc_frequency if handle.wpr_handle else None,
            ) if value is not None
        }
        frequency = next(iter(frequencies)) if len(frequencies) == 1 else None
        alignment = fit_qpc_utc_alignment(anchors, frequency or 0)
        handle.clock_alignment = alignment
        first_qpc = artifact.live_quality.first_sample_qpc if artifact.live_quality else None
        mapped_first_sample = None
        if first_qpc is not None and alignment.valid:
            try:
                mapped_first_sample = alignment.map_ticks(first_qpc)
            except Exception:
                mapped_first_sample = None
        self.store.write_json(
            handle.paths.clock_sync_path,
            {
                "schema_version": 1,
                "source_clock_domain": "windows_qpc",
                "target_clock_domain": "windows_utc",
                "qpc_frequency": frequency,
                "presentmon_started_at": artifact.started_at,
                "presentmon_stopped_at": artifact.ended_at,
                "wpr_start_requested_at_utc_ns": (
                    handle.wpr_handle.clock_anchors[0].reference_ns
                    if handle.wpr_handle and handle.wpr_handle.clock_anchors else None
                ),
                "wpr_stop_completed_at_utc_ns": (
                    handle.wpr_quality.clock_anchors[-1].reference_ns
                    if handle.wpr_quality and handle.wpr_quality.clock_anchors else None
                ),
                "first_presentmon_sample_qpc": first_qpc,
                "first_presentmon_sample_utc_ns": mapped_first_sample,
                "presentmon_raw_sha256": capture_sha256,
                "presentmon_raw_size_bytes": capture_size,
                "anchors": [asdict(anchor) for anchor in anchors],
                "alignment": asdict(alignment),
            },
        )
        candidate_rows = []
        for candidate in artifact.stutter_candidates:
            row = asdict(candidate)
            row["timestamp_utc_ns"] = None
            if alignment.valid:
                try:
                    row["timestamp_utc_ns"] = alignment.map_ticks(candidate.qpc_ticks)
                except Exception:
                    pass
            candidate_rows.append(row)
        self.store.write_json(
            handle.paths.stutter_candidates_path,
            {
                "schema_version": 1,
                "clock_domain": "windows_qpc",
                "qpc_frequency": frequency,
                "source_capture_sha256": capture_sha256,
                "events": candidate_rows,
                "quality": asdict(artifact.live_quality) if artifact.live_quality else None,
            },
        )
        return capture_sha256

    def _process_etw(self, handle: SessionHandle, artifact: CaptureArtifact) -> None:
        if handle.request.diagnostics_mode != "stutter_light":
            return
        if handle.wpr_handle is None:
            status = "wpr_start_failed" if handle.wpr_start_error else "wpr_unavailable"
            handle.etw_normalization_quality = EtwNormalizationQuality(
                status, (), ("cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"), 0, 0,
            )
            handle.etw_correlation = correlate_stutter_candidates(
                artifact.stutter_candidates, (), handle.clock_alignment or fit_qpc_utc_alignment((), 0),
                source_status=status,
            )
            return
        if handle.wpr_quality is None or handle.wpr_quality.status not in {"stopped", "stopped_after_retry"} or not handle.wpr_quality.etl_path:
            status = handle.wpr_quality.status if handle.wpr_quality else "wpr_stop_unavailable"
            handle.etw_normalization_quality = EtwNormalizationQuality(
                status, (), ("cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"), 0, 0,
            )
            handle.etw_correlation = correlate_stutter_candidates(
                artifact.stutter_candidates, (), handle.clock_alignment or fit_qpc_utc_alignment((), 0),
                source_status=status,
                capture_start_utc_ns=self._etw_capture_bounds(handle)[0],
                capture_stop_utc_ns=self._etw_capture_bounds(handle)[1],
            )
            return
        handle.etw_extraction_result = self.etw_adapter.extract(
            Path(handle.wpr_quality.etl_path),
            handle.paths.etw_raw_directory,
            target_executable=PureWindowsPath(
                handle.request.process_identity.executable_path or handle.request.process_identity.name
            ).name,
        )
        if handle.etw_extraction_result.status != "extracted":
            handle.etw_normalization_quality = EtwNormalizationQuality(
                handle.etw_extraction_result.status,
                (),
                ("cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"),
                0,
                0,
            )
            handle.etw_correlation = correlate_stutter_candidates(
                artifact.stutter_candidates, (), handle.clock_alignment or fit_qpc_utc_alignment((), 0),
                source_status=handle.etw_extraction_result.status,
                capture_start_utc_ns=self._etw_capture_bounds(handle)[0],
                capture_stop_utc_ns=self._etw_capture_bounds(handle)[1],
            )
            return
        handle.etw_normalization_quality = self.etw_normalizer.normalize(
            handle.paths.etw_raw_directory,
            handle.paths.etw_normalized_path,
            source_artifact_sha256=handle.wpr_quality.etl_sha256,
        )
        handle.etw_correlation = correlate_stutter_candidates(
            artifact.stutter_candidates,
            iter_normalized_records(handle.paths.etw_normalized_path)
            if handle.paths.etw_normalized_path.is_file() else (),
            handle.clock_alignment or fit_qpc_utc_alignment((), 0),
            available_categories=handle.etw_normalization_quality.available_categories,
            source_status=handle.etw_normalization_quality.status,
            capture_start_utc_ns=self._etw_capture_bounds(handle)[0],
            capture_stop_utc_ns=self._etw_capture_bounds(handle)[1],
            # Memory-mode WPR is circular. Session anchors bound recording
            # activity, but do not establish the oldest event retained in ETL.
            trace_coverage_status="unknown",
            trace_loss_status=self._etw_loss_status(handle.wpr_quality),
        )

    @staticmethod
    def _etw_capture_bounds(handle: SessionHandle) -> tuple[int | None, int | None]:
        """Return WPR recording activity bounds, not proof of ETL retention."""

        if (
            handle.wpr_handle is None
            or not handle.wpr_handle.started
            or not handle.wpr_handle.start_confirmed
            or handle.wpr_quality is None
            or handle.clock_alignment is None
            or not handle.clock_alignment.valid
        ):
            return None, None
        start = next(
            (anchor for anchor in reversed(handle.wpr_handle.clock_anchors)
             if anchor.label in {"wpr_started", "wpr_start_verified_after_timeout"}),
            None,
        )
        stop = next(
            (anchor for anchor in handle.wpr_quality.clock_anchors
             if anchor.label == "wpr_stop_requested"),
            None,
        )
        if start is None or stop is None:
            return None, None
        try:
            return handle.clock_alignment.map_ticks(start.source_ticks), handle.clock_alignment.map_ticks(stop.source_ticks)
        except Exception:
            return None, None

    @staticmethod
    def _etw_loss_status(quality: WprCaptureQuality | None) -> str:
        """Classify only verified zero-loss totals as safe for absence evidence."""

        if quality is None:
            return "unknown"
        if (
            type(quality.events_lost) is int and quality.events_lost > 0
        ) or (
            type(quality.lost_buffers) is int and quality.lost_buffers > 0
        ):
            return "loss_detected"
        if (
            type(quality.events_lost) is int
            and quality.events_lost == 0
            and quality.events_lost_status == "measured_by_xperf_tracestats"
            and type(quality.lost_buffers) is int
            and quality.lost_buffers == 0
            and quality.lost_buffers_status == "measured_by_xperf_tracestats"
        ):
            return "verified_zero"
        return "unknown"

    def _read_capture(
        self,
        paths: SessionPaths,
        artifact: CaptureArtifact,
        *,
        expected_process_id: int | None = None,
    ) -> CaptureData:
        self._validate_artifact(artifact)
        expected = paths.capture_path.resolve()
        actual = artifact.output_path.resolve()
        if actual != expected:
            raise SessionError("PresentMonの出力先がセッション外または想定外です")
        try:
            if not actual.is_file() or actual.stat().st_size == 0:
                raise SessionError("PresentMonのCSVが生成されていないか空です")
        except OSError as exc:
            raise SessionError(f"PresentMonのCSVを確認できません: {exc}") from exc
        try:
            return self.csv_reader.read(
                actual,
                expected_process_id=expected_process_id,
                qpc_frequency=artifact.qpc_frequency,
            )
        except CsvReadError:
            raise
        except (TypeError, ValueError) as exc:
            raise SessionError(f"CSVの対象PIDを検証できません: {exc}") from exc

    def _read_status_values(self, paths: SessionPaths) -> dict[str, Any]:
        """Read the just-written session status for the offline AI handoff."""

        try:
            return self.status_reader.read(f"{paths.session_id}/status.json").values
        except StatusReadError as exc:
            raise SessionError(f"セッションstatusを読み取れません: {exc}") from exc

    @staticmethod
    def _validate_artifact(artifact: object) -> None:
        if not isinstance(artifact, CaptureArtifact):
            raise SessionError("collectorが無効なCaptureArtifactを返しました")
        if not isinstance(artifact.output_path, Path):
            raise SessionError("PresentMonの出力パスが不正です")

    def _write_manifest(
        self,
        paths: SessionPaths,
        identity: ProcessIdentity,
        request: CaptureRequest,
        state: SessionState,
        created_at: datetime,
        updated_at: datetime,
        *,
        window_title: str | None = None,
        artifact: CaptureArtifact | None = None,
        wpr_handle: WprCaptureHandle | None = None,
        wpr_quality: WprCaptureQuality | None = None,
        wpr_start_error: str | None = None,
        wpr_stop_error: str | None = None,
        wpr_recovery_outcomes: tuple[WprRecoveryOutcome, ...] = (),
        activity_filter: ActivityFilterReport | None = None,
    ) -> None:
        self.store.write_json(
            paths.manifest_path,
            {
                "schema_version": 1,
                "session_id": paths.session_id,
                "state": state,
                "created_at": created_at,
                "updated_at": updated_at,
                "process": _identity_json(identity, window_title),
                "capture": {
                    "output_path": paths.capture_path.name,
                    "session_name": request.session_name,
                    "frame_generation": request.frame_generation,
                    "edge_trim_seconds": request.edge_trim_seconds,
                    "v2_metrics": request.v2_metrics,
                    "terminate_on_process_exit": request.terminate_on_process_exit,
                    "preset_id": request.preset_id,
                    "preset_label": request.preset_label,
                    "diagnostics_mode": request.diagnostics_mode,
                    "live_stutter_detection": request.live_stutter_detection,
                    "collector": _collector_json(self.collector),
                },
                "diagnostics": _wpr_quality_json(
                    wpr_quality, wpr_handle, wpr_start_error, wpr_stop_error,
                    wpr_recovery_outcomes,
                ),
                "diagnostics_artifacts": {
                    "etl_path": paths.wpr_etl_path.name if wpr_handle else None,
                    "normalizer_path": paths.etw_normalized_path.name if paths.etw_normalized_path.is_file() else None,
                    "clock_sync_path": paths.clock_sync_path.name if paths.clock_sync_path.is_file() else None,
                    "stutter_candidates_path": paths.stutter_candidates_path.name if paths.stutter_candidates_path.is_file() else None,
                },
                "analysis": {
                    "output_path": paths.analysis_path.name,
                    "ai_prompt_path": paths.ai_prompt_path.name,
                    "foreground_timeline_path": (
                        paths.foreground_timeline_path.name
                        if paths.foreground_timeline_path.is_file() else None
                    ),
                },
                "activity_filter": activity_filter.to_json() if activity_filter is not None else None,
                "artifact": _artifact_json(artifact) if artifact else None,
            },
        )

    def _write_status(
        self,
        paths: SessionPaths,
        identity: ProcessIdentity,
        state: SessionState,
        started_at: datetime,
        updated_at: datetime,
        error: BaseException | None = None,
        *,
        window_title: str | None = None,
        artifact: CaptureArtifact | None = None,
        wpr_handle: WprCaptureHandle | None = None,
        wpr_quality: WprCaptureQuality | None = None,
        wpr_start_error: str | None = None,
        wpr_stop_error: str | None = None,
        wpr_recovery_outcomes: tuple[WprRecoveryOutcome, ...] = (),
    ) -> None:
        self.store.write_json(
            paths.status_path,
            {
                "schema_version": 1,
                "session_id": paths.session_id,
                "state": state,
                "started_at": started_at,
                "updated_at": updated_at,
                "process": _identity_json(identity, window_title),
                "artifact": _artifact_json(artifact) if artifact else None,
                "diagnostics": _wpr_quality_json(
                    wpr_quality, wpr_handle, wpr_start_error, wpr_stop_error,
                    wpr_recovery_outcomes,
                ),
                "error": {"type": type(error).__name__, "message": str(error)} if error else None,
            },
        )


def _identity_json(identity: ProcessIdentity, window_title: str | None = None) -> dict[str, Any]:
    from .processes import display_name_for_executable, format_process_label

    payload: dict[str, Any] = {
        "pid": identity.pid,
        "name": identity.name,
        "executable_path": identity.executable_path,
        "started_at": identity.started_at,
    }
    display_name = display_name_for_executable(identity.executable_path)
    if display_name is not None:
        payload["display_name"] = display_name[:128]
    if isinstance(window_title, str) and window_title.strip():
        payload["window_title"] = " ".join(window_title.split())[:512]
    return payload


def _file_digest(path: Path) -> tuple[str | None, int | None]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
    except OSError:
        return None, None
    return digest.hexdigest(), size


def _artifact_json(artifact: CaptureArtifact) -> dict[str, Any]:
    return {
        "output_path": artifact.output_path.name,
        "returncode": artifact.returncode,
        "started_at": artifact.started_at,
        "ended_at": artifact.ended_at,
        "forced_termination": artifact.forced_termination,
        "stdout": artifact.stdout,
        "stderr": artifact.stderr,
        "live_capture_quality": asdict(artifact.live_quality) if artifact.live_quality else None,
        "qpc_frequency": artifact.qpc_frequency,
        "live_stutter_candidate_count": len(artifact.stutter_candidates),
        "clock_anchors": [asdict(item) for item in artifact.clock_anchors],
    }


def _wpr_quality_json(
    quality: WprCaptureQuality | None,
    handle: WprCaptureHandle | None,
    start_error: str | None,
    stop_error: str | None = None,
    recovery_outcomes: tuple[WprRecoveryOutcome, ...] = (),
) -> dict[str, Any] | None:
    if quality is not None:
        result = asdict(quality)
    elif handle is not None:
        result = {
            "status": handle.status,
            "started": handle.started,
            "stopped": False,
            "instance_name": handle.instance_name,
            "profile": handle.profile_path.name,
            "profile_sha256": handle.profile_sha256 or None,
            "logging_mode": "memory_circular",
            "system_buffer_size_kb": 256,
            "system_buffer_count": 128,
            "reserved_buffer_bytes": 256 * 1024 * 128,
            "measured_buffer_memory_bytes": None,
            "buffer_memory_status": "configured_capacity_only",
            "lost_buffers": None,
            "lost_buffers_status": "unknown",
            "wpr_version": handle.wpr_version,
            "qpc_frequency": handle.qpc_frequency,
            "start_elapsed_ms": handle.start_elapsed_ms,
            "stop_elapsed_ms": None,
            "etl_path": None,
            "etl_size_bytes": None,
            "etl_sha256": None,
            "events_lost": None,
            "events_lost_status": "unknown",
            "message": handle.message,
            "capture_duration_ms": None,
            "clock_anchors": [asdict(anchor) for anchor in handle.clock_anchors],
            "start_confirmed": handle.start_confirmed,
        }
    elif start_error:
        result = {"status": "start_failed", "started": False, "stopped": False, "message": start_error}
    elif recovery_outcomes:
        result = {"status": "recovery_checked", "started": False, "stopped": False}
    else:
        return None
    if stop_error:
        result["stop_error"] = stop_error
    if start_error:
        result["start_error"] = start_error
    if recovery_outcomes:
        result["recovery_outcomes"] = [asdict(item) for item in recovery_outcomes]
    return result


def _wpr_recovery_outcomes(collector: object) -> tuple[WprRecoveryOutcome, ...]:
    values = getattr(collector, "recovery_outcomes", ())
    if not isinstance(values, (tuple, list)):
        return ()
    return tuple(dict.fromkeys(item for item in values if isinstance(item, WprRecoveryOutcome)))


def _artifact_warnings(artifact: CaptureArtifact) -> tuple[str, ...]:
    warnings: list[str] = []
    if artifact.returncode not in (None, 0):
        warnings.append(f"PresentMonが終了コード{artifact.returncode}を返しました。CSVは部分的な可能性があります。")
    if artifact.forced_termination:
        warnings.append("PresentMonの停止がタイムアウトしたため、強制終了しました。")
    if artifact.live_quality is not None and artifact.live_quality.status != "available":
        warnings.append(f"PresentMonのリアルタイム検知品質: {artifact.live_quality.status}.")
    if (
        artifact.live_quality is not None
        and artifact.live_quality.presentmon_events_lost is not None
        and artifact.live_quality.presentmon_events_lost > 0
    ):
        warnings.append(
            "PresentMonがETW event lossを"
            f"{artifact.live_quality.presentmon_events_lost:,}件報告しました。"
            "フレームイベントが一部欠落している可能性があります。"
        )
    if artifact.live_quality is not None and artifact.live_quality.candidates_dropped:
        warnings.append(f"スタッター候補{artifact.live_quality.candidates_dropped}件を上限のため保持できませんでした。")
    return tuple(warnings)


def _diagnostic_warnings(
    quality: WprCaptureQuality | None,
    start_error: str | None,
    stop_error: str | None,
    normalization: EtwNormalizationQuality | None,
    recovery_outcomes: tuple[WprRecoveryOutcome, ...] = (),
) -> tuple[str, ...]:
    warnings: list[str] = []
    if start_error:
        warnings.append(start_error)
    if quality is not None and quality.status not in {"stopped", "stopped_after_retry"}:
        warnings.append(f"WPR/ETW診断を利用できません: {quality.status}（PresentMon計測は継続しました）。")
    if stop_error:
        warnings.append(stop_error)
    if normalization is not None and normalization.status not in {"available", "partial"}:
        warnings.append(f"ETWの停止後正規化を利用できません: {normalization.status}.")
    for outcome in recovery_outcomes:
        if outcome.status in {"recovered", "already_recovered", "inactive", "already_inactive"}:
            continue
        if outcome.status == "owner_still_active":
            message = "以前のWPR sessionのowner processがまだ動作中のため、自動回収を見送りました"
        elif outcome.status == "within_stale_grace":
            message = "以前のWPR sessionはstale判定の猶予期間内のため、自動回収を見送りました"
        elif outcome.status == "recovery_in_progress":
            message = "以前のWPR sessionは別の回収処理が進行中のため、自動回収を見送りました"
        else:
            message = "以前のWPR sessionは所有権を確認できなかったため自動回収を見送りました"
        warnings.append(
            f"{message}（{outcome.status}）。foreign session保護のため停止せず、"
            "WPR診断が制限される可能性があります。"
        )
    return tuple(warnings)


def _collector_json(collector: CaptureBackend) -> dict[str, Any]:
    executable = getattr(collector, "executable_path", None)
    return {
        "name": type(collector).__name__,
        "executable": executable.name if isinstance(executable, Path) else None,
        "version": getattr(collector, "component_version", None),
        "upstream_tag": getattr(collector, "upstream_tag", None),
        "upstream_commit": getattr(collector, "upstream_commit", None),
        "sha256": getattr(collector, "expected_sha256", None),
    }


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        normalized = (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value.astimezone(timezone.utc)
        )
        return normalized.isoformat()
    if isinstance(value, Path):
        return value.as_posix()
    raise TypeError(f"JSONに変換できない値です: {type(value).__name__}")
