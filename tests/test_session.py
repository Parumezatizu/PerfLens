from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.collector import CaptureArtifact, CaptureHandle, CaptureRequest
from perflens.automation import CapturePreset
from perflens.artifact_store import FilesystemArtifactStore
from perflens.processes import ProcessCandidate, ProcessIdentity
from perflens.session import SessionError, SessionOrchestrator
from perflens.status_reader import StatusReader


FIXTURES = Path(__file__).parent / "fixtures"


class FakeProvider:
    def __init__(self, valid: bool = True) -> None:
        self.valid = valid

    def list_candidates(self, include_low_confidence: bool = False) -> tuple[ProcessCandidate, ...]:
        return ()

    def validate_identity(self, identity: ProcessIdentity) -> bool:
        return self.valid and identity.pid > 0


class FakeCollector:
    def __init__(self, fixture: Path = FIXTURES / "presentmon.csv") -> None:
        self.fixture = fixture
        self.started: CaptureHandle | None = None
        self.stop_calls = 0

    def start(self, request: CaptureRequest) -> CaptureHandle:
        self.started = CaptureHandle(
            request=request,
            started_at=datetime.now(timezone.utc),
            process=object(),
        )
        return self.started

    def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
        assert self.started is handle
        self.stop_calls += 1
        shutil.copyfile(self.fixture, handle.request.output_path)
        ended_at = datetime.now(timezone.utc)
        return CaptureArtifact(
            output_path=handle.request.output_path,
            returncode=0,
            started_at=handle.started_at,
            ended_at=ended_at,
        )


def identity() -> ProcessIdentity:
    return ProcessIdentity(
        pid=4321,
        name="game.exe",
        executable_path=r"C:\Games\game.exe",
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_session_runs_capture_then_post_capture_analysis(tmp_path: Path) -> None:
    collector = FakeCollector()
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)

    handle = orchestrator.start(identity())

    assert handle.state == "capturing"
    assert orchestrator.active_session is handle
    capturing_status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert capturing_status["state"] == "capturing"
    assert capturing_status["process"]["pid"] == 4321
    assert capturing_status["session_id"] == handle.paths.session_id
    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert manifest["capture"]["session_name"] == handle.paths.session_id
    assert manifest["capture"]["preset_id"] == "standard"
    assert manifest["capture"]["preset_label"] == "標準（v2メトリクス）"
    assert manifest["analysis"]["ai_prompt_path"] == "ai_analysis_prompt.md"

    result = orchestrator.stop(handle)

    assert result.paths.capture_path.is_file()
    assert result.paths.analysis_path.is_file()
    assert result.paths.ai_prompt_path.is_file()
    assert result.paths.manifest_path.is_file()
    assert result.paths.status_path.is_file()
    assert result.analysis.summary.frame_count == len(result.capture.samples)
    assert result.diagnostic.kind == "GPU"
    assert result.warnings == ()
    assert orchestrator.active_session is None
    assert handle.state == "completed"
    assert json.loads(result.paths.status_path.read_text(encoding="utf-8"))["state"] == "completed"
    status_document = StatusReader(tmp_path / "sessions").read(
        f"{result.paths.session_id}/status.json"
    )
    assert status_document.values["state"] == "completed"
    analysis_document = json.loads(result.paths.analysis_path.read_text(encoding="utf-8"))
    assert analysis_document["schema_version"] == 1
    assert analysis_document["ingestion_quality"]["total_row_count"] > 0
    assert analysis_document["column_mapping"]["frame_time"] == "MsBetweenPresents"
    assert analysis_document["ai_prompt_path"] == "ai_analysis_prompt.md"
    assert analysis_document["diagnostic"]["kind"] == "GPU"
    assert analysis_document["warnings"] == []
    ai_prompt = result.paths.ai_prompt_path.read_text(encoding="utf-8")
    assert "## 結論" in ai_prompt
    assert "## 制約・欠損" in ai_prompt
    assert str(tmp_path) not in ai_prompt
    ai_payload = json.loads(ai_prompt.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert ai_payload["status_values"]["state"] == "analyzing"


def test_session_bridges_completed_v0_session_to_platform_artifacts(tmp_path: Path) -> None:
    platform_store = FilesystemArtifactStore(tmp_path / "platform")
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), FakeCollector(), platform_store=platform_store
    )

    result = orchestrator.stop(orchestrator.start(identity()))

    assert result.platform_manifest is not None
    manifest = result.platform_manifest
    assert manifest.run.run_id == f"legacy:{result.paths.session_id}"
    assert {artifact.role for artifact in manifest.artifacts} >= {
        "raw_capture", "normalized", "analysis"
    }
    assert all(artifact.producer for artifact in manifest.artifacts)
    assert result.frame_time_view is not None
    assert result.frame_time_view.run_id == manifest.run.run_id
    assert result.frame_time_view.points
    assert result.frame_time_view.frame_time_p50_ms is not None
    assert result.frame_time_view.frame_time_p95_ms is not None
    assert result.frame_time_view.frame_time_p99_ms is not None
    assert result.platform_reanalysis is not None
    assert result.platform_reanalysis.report.run_id == manifest.run.run_id
    raw = next(artifact for artifact in manifest.artifacts if artifact.role == "raw_capture")
    with platform_store.open(raw) as stream:
        assert stream.read() == result.paths.capture_path.read_bytes()


def test_session_applies_named_capture_preset_to_request_and_manifest(tmp_path: Path) -> None:
    preset = CapturePreset("compatibility", "互換", v2_metrics=False)
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        FakeCollector(),
        capture_preset=preset,
    )

    handle = orchestrator.start(identity())
    assert handle.request.preset_id == "compatibility"
    assert handle.request.preset_label == "互換"
    assert handle.request.v2_metrics is False
    result = orchestrator.stop(handle)
    manifest = json.loads(result.paths.manifest_path.read_text(encoding="utf-8"))

    assert manifest["capture"]["preset_id"] == "compatibility"
    assert manifest["capture"]["preset_label"] == "互換"
    assert manifest["capture"]["v2_metrics"] is False


def test_session_returns_v0_result_when_platform_pipeline_fails(tmp_path: Path) -> None:
    class FailingPlatformStore(FilesystemArtifactStore):
        def put(self, artifact, source):
            raise OSError("platform store unavailable")

    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        FakeCollector(),
        platform_store=FailingPlatformStore(tmp_path / "platform"),
    )

    handle = orchestrator.start(identity())
    result = orchestrator.stop(handle)

    assert result.platform_manifest is None
    assert result.frame_time_view is None
    assert result.platform_reanalysis is None
    assert result.paths.analysis_path.is_file()
    assert result.paths.ai_prompt_path.is_file()
    assert handle.state == "completed"
    assert any("Platform Artifact連携に失敗しました" in warning for warning in result.warnings)


def test_session_keeps_platform_result_when_view_build_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    platform_store = FilesystemArtifactStore(tmp_path / "platform")

    def fail_view(*_args: object, **_kwargs: object) -> None:
        raise ValueError("view unavailable")

    monkeypatch.setattr("perflens.session.build_frame_time_view", fail_view)
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), FakeCollector(), platform_store=platform_store
    )

    result = orchestrator.stop(orchestrator.start(identity()))

    assert result.platform_manifest is not None
    assert result.frame_time_view is None
    assert result.platform_reanalysis is not None
    assert result.paths.analysis_path.is_file()
    assert any("Platform Artifact連携に失敗しました: ValueError" == warning for warning in result.warnings)


def test_session_revalidates_process_before_creating_capture(tmp_path: Path) -> None:
    collector = FakeCollector()
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(valid=False), collector
    )

    with pytest.raises(SessionError, match="PID"):
        orchestrator.start(identity())

    assert collector.started is None
    assert list((tmp_path / "sessions").iterdir()) == []


def test_session_rejects_second_active_capture(tmp_path: Path) -> None:
    collector = FakeCollector()
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="すでに計測中"):
        orchestrator.start(identity())

    orchestrator.stop(handle)


def test_session_keeps_failed_status_when_csv_is_missing(tmp_path: Path) -> None:
    class MissingCsvCollector(FakeCollector):
        def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
            self.stop_calls += 1
            return CaptureArtifact(
                output_path=handle.request.output_path,
                returncode=1,
                started_at=handle.started_at,
                ended_at=datetime.now(timezone.utc),
            )

    collector = MissingCsvCollector()
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="CSV"):
        orchestrator.stop(handle)

    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert status["state"] == "failed"
    assert status["error"]["type"] == "SessionError"
    assert handle.state == "failed"
    assert orchestrator.active_session is None


def test_session_rejects_csv_for_a_different_process_id(tmp_path: Path) -> None:
    collector = FakeCollector(FIXTURES / "presentmon_official.csv")
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="ProcessID"):
        orchestrator.stop(handle)

    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert status["state"] == "failed"


def test_session_rejects_artifact_from_unexpected_output_path(tmp_path: Path) -> None:
    class WrongPathCollector(FakeCollector):
        def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
            return CaptureArtifact(
                output_path=handle.request.output_path.parent / "other.csv",
                returncode=0,
                started_at=handle.started_at,
                ended_at=datetime.now(timezone.utc),
            )

    collector = WrongPathCollector()
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="想定外"):
        orchestrator.stop(handle)

    assert json.loads(handle.paths.status_path.read_text(encoding="utf-8"))["state"] == "failed"


def test_session_rejects_invalid_collector_artifact_and_records_failure(
    tmp_path: Path,
) -> None:
    class InvalidArtifactCollector(FakeCollector):
        def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> object:
            return object()

    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), InvalidArtifactCollector()
    )
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="CaptureArtifact"):
        orchestrator.stop(handle)

    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert status["state"] == "failed"
    assert status["error"]["type"] == "SessionError"


def test_session_marks_manifest_failed_when_ai_prompt_generation_fails(
    tmp_path: Path,
) -> None:
    class FailingPromptBuilder:
        def build(self, *args: object, **kwargs: object) -> str:
            raise RuntimeError("prompt generation failed")

    collector = FakeCollector()
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        collector,
        ai_prompt_builder=FailingPromptBuilder(),  # type: ignore[arg-type]
    )
    handle = orchestrator.start(identity())

    with pytest.raises(SessionError, match="解析"):
        orchestrator.stop(handle)

    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert manifest["state"] == "failed"
    assert status["state"] == "failed"
    assert manifest["artifact"]["output_path"] == "capture.csv"
    assert handle.paths.analysis_path.is_file()
    assert not handle.paths.ai_prompt_path.exists()


def test_session_keeps_warnings_for_nonzero_or_forced_capture(tmp_path: Path) -> None:
    class WarningCollector(FakeCollector):
        def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
            shutil.copyfile(self.fixture, handle.request.output_path)
            return CaptureArtifact(
                output_path=handle.request.output_path,
                returncode=7,
                started_at=handle.started_at,
                ended_at=datetime.now(timezone.utc),
                forced_termination=True,
            )

    collector = WarningCollector()
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), collector)
    handle = orchestrator.start(identity())

    result = orchestrator.stop(handle)

    assert len(result.warnings) == 2
    analysis_document = json.loads(result.paths.analysis_path.read_text(encoding="utf-8"))
    assert len(analysis_document["warnings"]) == 2
