"""End-to-end measurement sessions for capture, persistence, and analysis."""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .ai_export import AiAnalysisPromptBuilder
from .analysis import AnalysisPipeline, AnalysisResult
from .automation import CapturePreset
from .artifact_store import FilesystemArtifactStore, RunManifest
from .collector import (
    CaptureArtifact,
    CaptureBackend,
    CaptureError,
    CaptureHandle,
    CaptureRequest,
)
from .csv_reader import CsvReadError, CsvReader
from .diagnostics import BottleneckDiagnostic, BottleneckAnalyzer
from .derived_artifacts import DerivedArtifactService
from .legacy_import import LegacySessionImporter
from .models import CaptureData
from .processes import ProcessCandidate, ProcessIdentity, ProcessProvider
from .reanalysis import ReanalysisResult
from .status_reader import StatusReadError, StatusReader
from .visualization import FrameTimeView, build_frame_time_view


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
    return Path("sessions")


def default_platform_root() -> Path:
    """Return the separate local root for Run/Artifact platform storage."""

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PerfLens" / "platform"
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


@dataclass(slots=True)
class SessionHandle:
    """Live session state returned after the collector has started."""

    paths: SessionPaths
    request: CaptureRequest
    collector_handle: CaptureHandle
    started_at: datetime
    state: SessionState = "capturing"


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
    ) -> None:
        self.store = SessionStore(session_root)
        self.process_provider = process_provider
        self.collector = collector
        self.csv_reader = csv_reader or CsvReader()
        self.analysis_pipeline = analysis_pipeline or AnalysisPipeline()
        self.bottleneck_analyzer = bottleneck_analyzer or BottleneckAnalyzer()
        self.ai_prompt_builder = ai_prompt_builder or AiAnalysisPromptBuilder()
        self.status_reader = status_reader or StatusReader(self.store.root_directory)
        self.platform_store = platform_store
        if capture_preset is not None and not isinstance(capture_preset, CapturePreset):
            raise TypeError("capture_presetはCapturePresetまたはNoneである必要があります")
        self.capture_preset = capture_preset or CapturePreset("standard", "標準（v2メトリクス）")
        self._active: SessionHandle | None = None

    @property
    def active_session(self) -> SessionHandle | None:
        return self._active

    def start_candidate(self, candidate: ProcessCandidate) -> SessionHandle:
        return self.start(candidate.identity)

    def start(self, identity: ProcessIdentity) -> SessionHandle:
        if self._active is not None:
            raise SessionError("すでに計測中のセッションがあります")
        if not isinstance(identity, ProcessIdentity):
            raise SessionError("対象プロセスのidentityが不正です")
        try:
            valid = self.process_provider.validate_identity(identity)
        except Exception as exc:
            raise SessionError(f"対象プロセスを再確認できません: {exc}") from exc
        if not valid:
            raise SessionError(
                "選択したプロセスを再確認できません。終了、PID再利用、または権限不足の可能性があります"
            )

        paths = self.store.create(identity)
        request = CaptureRequest(
            identity,
            paths.capture_path,
            v2_metrics=self.capture_preset.v2_metrics,
            terminate_on_process_exit=self.capture_preset.terminate_on_process_exit,
            session_name=paths.session_id,
            preset_id=self.capture_preset.preset_id,
            preset_label=self.capture_preset.label,
        )
        created_at = datetime.now(timezone.utc)
        try:
            self._write_manifest(paths, identity, request, "ready", created_at, created_at)
            self._write_status(paths, identity, "ready", created_at, created_at)
        except Exception as exc:
            failed_at = datetime.now(timezone.utc)
            try:
                self._write_manifest(paths, identity, request, "failed", created_at, failed_at)
                self._write_status(paths, identity, "failed", created_at, failed_at, exc)
            except Exception:
                pass
            if isinstance(exc, SessionError):
                raise
            raise SessionError(f"計測状態を初期化できません: {exc}") from exc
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
            failed_at = datetime.now(timezone.utc)
            self._write_manifest(paths, identity, request, "failed", created_at, failed_at)
            self._write_status(paths, identity, "failed", created_at, failed_at, exc)
            if isinstance(exc, SessionError):
                raise
            raise SessionError(f"PresentMonを起動できません: {exc}") from exc

        started_at = getattr(collector_handle, "started_at", datetime.now(timezone.utc))
        handle = SessionHandle(paths, request, collector_handle, started_at)
        self._active = handle
        try:
            self._write_manifest(paths, identity, request, "capturing", created_at, started_at)
            self._write_status(paths, identity, "capturing", created_at, started_at)
        except (SessionError, OSError, ValueError, TypeError) as exc:
            self._active = None
            try:
                self.collector.stop(collector_handle, timeout_seconds=1.0)
            except Exception:
                pass
            failed_at = datetime.now(timezone.utc)
            try:
                self._write_manifest(paths, identity, request, "failed", created_at, failed_at)
                self._write_status(paths, identity, "failed", created_at, failed_at, exc)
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
            self._write_status(
                handle.paths,
                handle.request.process_identity,
                "stopping",
                handle.started_at,
                datetime.now(timezone.utc),
            )
            artifact = self.collector.stop(handle.collector_handle, timeout_seconds)
            self._validate_artifact(artifact)
            handle.state = "analyzing"
            self._write_status(
                handle.paths,
                handle.request.process_identity,
                "analyzing",
                handle.started_at,
                datetime.now(timezone.utc),
                artifact=artifact,
            )
            status_values = self._read_status_values(handle.paths)
            capture = self._read_capture(
                handle.paths,
                artifact,
                expected_process_id=handle.request.process_identity.pid,
            )
            analysis = self.analysis_pipeline.run(capture)
            diagnostic = self.bottleneck_analyzer.analyze(capture, analysis)
            warnings = _artifact_warnings(artifact)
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
                    "stutter_candidates": [asdict(item) for item in analysis.stutter_candidates],
                    "missing_telemetry": list(analysis.missing_telemetry),
                    "diagnostic": asdict(diagnostic),
                },
            )
            # Keep the local diagnosis durable before the optional manual-AI
            # handoff. A prompt formatting or disk error must not erase the
            # result that PerfLens itself already computed.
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
            self.store.write_text(handle.paths.ai_prompt_path, ai_prompt)
            handle.state = "completed"
            completed_at = datetime.now(timezone.utc)
            self._write_manifest(
                handle.paths,
                handle.request.process_identity,
                handle.request,
                "completed",
                handle.started_at,
                completed_at,
                artifact=artifact,
            )
            self._write_status(
                handle.paths,
                handle.request.process_identity,
                "completed",
                handle.started_at,
                completed_at,
                artifact=artifact,
            )
            platform_manifest: RunManifest | None = None
            frame_time_view: FrameTimeView | None = None
            platform_reanalysis: ReanalysisResult | None = None
            if self.platform_store is not None:
                try:
                    imported = LegacySessionImporter(self.platform_store).import_session(
                        handle.paths.directory
                    )
                    persisted = DerivedArtifactService(self.platform_store).persist(imported.run.run_id)
                    platform_manifest = persisted.manifest
                    platform_reanalysis = persisted.reanalysis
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
            return self.csv_reader.read(actual, expected_process_id=expected_process_id)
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
        artifact: CaptureArtifact | None = None,
    ) -> None:
        self.store.write_json(
            paths.manifest_path,
            {
                "schema_version": 1,
                "session_id": paths.session_id,
                "state": state,
                "created_at": created_at,
                "updated_at": updated_at,
                "process": _identity_json(identity),
                "capture": {
                    "output_path": paths.capture_path.name,
                    "session_name": request.session_name,
                    "v2_metrics": request.v2_metrics,
                    "terminate_on_process_exit": request.terminate_on_process_exit,
                    "preset_id": request.preset_id,
                    "preset_label": request.preset_label,
                    "collector": _collector_json(self.collector),
                },
                "analysis": {
                    "output_path": paths.analysis_path.name,
                    "ai_prompt_path": paths.ai_prompt_path.name,
                },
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
        artifact: CaptureArtifact | None = None,
    ) -> None:
        self.store.write_json(
            paths.status_path,
            {
                "schema_version": 1,
                "session_id": paths.session_id,
                "state": state,
                "started_at": started_at,
                "updated_at": updated_at,
                "process": _identity_json(identity),
                "artifact": _artifact_json(artifact) if artifact else None,
                "error": {"type": type(error).__name__, "message": str(error)} if error else None,
            },
        )


def _identity_json(identity: ProcessIdentity) -> dict[str, Any]:
    return {
        "pid": identity.pid,
        "name": identity.name,
        "executable_path": identity.executable_path,
        "started_at": identity.started_at,
    }


def _artifact_json(artifact: CaptureArtifact) -> dict[str, Any]:
    return {
        "output_path": artifact.output_path.name,
        "returncode": artifact.returncode,
        "started_at": artifact.started_at,
        "ended_at": artifact.ended_at,
        "forced_termination": artifact.forced_termination,
        "stdout": artifact.stdout,
        "stderr": artifact.stderr,
    }


def _artifact_warnings(artifact: CaptureArtifact) -> tuple[str, ...]:
    warnings: list[str] = []
    if artifact.returncode not in (None, 0):
        warnings.append(f"PresentMonが終了コード{artifact.returncode}を返しました。CSVは部分的な可能性があります。")
    if artifact.forced_termination:
        warnings.append("PresentMonの停止がタイムアウトしたため、強制終了しました。")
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
