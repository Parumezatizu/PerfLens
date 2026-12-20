from __future__ import annotations

import json
import gzip
import hashlib
import os
import shutil
from dataclasses import replace
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.collector import (
    CaptureArtifact,
    CaptureHandle,
    CaptureRequest,
    LiveCaptureQuality,
)
from perflens.clock_sync import ClockAnchor
from perflens.automation import CapturePreset
from perflens.artifact_store import FilesystemArtifactStore
from perflens.processes import ProcessCandidate, ProcessIdentity
from perflens.session import (
    SessionError,
    default_platform_root,
    default_session_root,
    SessionOrchestrator,
    _artifact_warnings,
    _diagnostic_warnings,
    _wpr_quality_json,
)
from perflens.status_reader import StatusReader
from perflens.etw_correlation import EtwExtractionResult
from perflens.stutter_detector import StutterCandidate
from perflens.wpr_collector import WprCaptureHandle, WprCaptureQuality, WprRecoveryOutcome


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


class LiveFakeCollector(FakeCollector):
    def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
        assert self.started is handle
        shutil.copyfile(self.fixture, handle.request.output_path)
        return CaptureArtifact(
            handle.request.output_path,
            0,
            handle.started_at,
            datetime.now(timezone.utc),
            stutter_candidates=(StutterCandidate(1, 60, 4321, 20_000, 67.0, 16.7, 25.0, 30.0, 4.0),),
            qpc_frequency=10_000,
            clock_anchors=(
                ClockAnchor(0, 1_800_000_000_000_000_000, 100, "presentmon_start"),
                ClockAnchor(30_000, 1_800_000_003_000_000_000, 100, "presentmon_stop"),
            ),
        )


class FakeWprCollector:
    def start(
        self, session_id: str, *, cleanup_etl_path: Path | None = None,
        ownership_record_path: Path | None = None,
    ) -> WprCaptureHandle:
        profile = Path("StutterLight.wprp")
        return WprCaptureHandle(
            f"PerfLens-{session_id[-8:]}", profile, "a" * 64, True, "started", None,
            1_800_000_000_010_000_000, 4.0, 10_000,
            (ClockAnchor(100, 1_800_000_000_010_000_000, 100, "wpr_started"),),
        )

    def stop(self, handle: WprCaptureHandle, etl_path: Path) -> WprCaptureQuality:
        etl_path.write_bytes(b"test ETL raw bytes")
        return WprCaptureQuality(
            status="stopped",
            started=True,
            stopped=True,
            instance_name=handle.instance_name,
            profile=handle.profile_path.name,
            profile_sha256=handle.profile_sha256,
            logging_mode="memory_circular",
            system_buffer_size_kb=256,
            system_buffer_count=128,
            reserved_buffer_bytes=32 * 1024 * 1024,
            start_elapsed_ms=4.0,
            stop_elapsed_ms=5.0,
            etl_path=str(etl_path),
            etl_size_bytes=etl_path.stat().st_size,
            etl_sha256=hashlib.sha256(etl_path.read_bytes()).hexdigest(),
            events_lost=0,
            events_lost_status="measured_by_xperf_tracestats",
            lost_buffers=0,
            lost_buffers_status="measured_by_xperf_tracestats",
            clock_anchors=(
                ClockAnchor(30_090, 1_800_000_003_009_000_000, 100, "wpr_stop_requested"),
                ClockAnchor(30_100, 1_800_000_003_010_000_000, 100, "wpr_stop_completed"),
            ),
        )


def test_incomplete_wpr_status_record_keeps_clock_frequency_and_start_evidence() -> None:
    handle = FakeWprCollector().start("session-clock-metadata")

    quality = _wpr_quality_json(None, handle, None)

    assert quality is not None
    assert quality["qpc_frequency"] == handle.qpc_frequency
    assert quality["start_confirmed"] is True
    assert quality["clock_anchors"] == [
        {
            "source_ticks": handle.clock_anchors[0].source_ticks,
            "reference_ns": handle.clock_anchors[0].reference_ns,
            "uncertainty_ns": handle.clock_anchors[0].uncertainty_ns,
            "label": handle.clock_anchors[0].label,
        }
    ]


def test_etw_loss_status_requires_both_measured_zero_counters(tmp_path: Path) -> None:
    collector = FakeWprCollector()
    handle = collector.start("test-session")
    quality = collector.stop(handle, tmp_path / "capture.etl")

    assert SessionOrchestrator._etw_loss_status(quality) == "verified_zero"
    assert SessionOrchestrator._etw_loss_status(replace(quality, events_lost=1)) == "loss_detected"
    assert SessionOrchestrator._etw_loss_status(replace(quality, lost_buffers=1)) == "loss_detected"
    assert SessionOrchestrator._etw_loss_status(
        replace(quality, lost_buffers=None, lost_buffers_status="unknown")
    ) == "unknown"
    assert SessionOrchestrator._etw_loss_status(replace(quality, events_lost=False)) == "unknown"
    assert SessionOrchestrator._etw_loss_status(replace(quality, events_lost=0.0)) == "unknown"


class FakeTraceProcessingAdapter:
    def extract(self, etl_path: Path, output_directory: Path, *, target_executable: str) -> EtwExtractionResult:
        assert etl_path.is_file()
        assert target_executable == "game.exe"
        output_directory.mkdir(parents=True)
        center = "2027-01-15T08:00:02.000000Z"
        with gzip.open(output_directory / "hard_faults.jsonl.gz", "wt", encoding="utf-8") as stream:
            stream.write(json.dumps({"timestamp_utc": "2027-01-15T08:00:01.990000Z", "process_id": 4321}) + "\n")
        with gzip.open(output_directory / "memory_utilization.jsonl.gz", "wt", encoding="utf-8") as stream:
            stream.write(json.dumps({"timestamp_utc": "2027-01-15T08:00:01.000000Z"}) + "\n")
            stream.write(json.dumps({"timestamp_utc": "2027-01-15T08:00:03.000000Z"}) + "\n")
        assert center
        return EtwExtractionResult("extracted", str(output_directory), 0, 2.0)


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
    assert handle.request.live_stutter_detection is True
    assert orchestrator.active_session is handle
    capturing_status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert capturing_status["state"] == "capturing"
    assert capturing_status["process"]["pid"] == 4321
    assert capturing_status["session_id"] == handle.paths.session_id
    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert manifest["capture"]["session_name"] == handle.paths.session_id
    assert manifest["capture"]["preset_id"] == "standard"
    assert manifest["capture"]["preset_label"] == "軽量（PresentMon）"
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


def test_session_integrates_wpr_etl_and_post_capture_etw_correlation(tmp_path: Path) -> None:
    platform_store = FilesystemArtifactStore(tmp_path / "platform")
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        LiveFakeCollector(),
        platform_store=platform_store,
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=FakeWprCollector(),  # type: ignore[arg-type]
        etw_adapter=FakeTraceProcessingAdapter(),  # type: ignore[arg-type]
    )

    result = orchestrator.stop(orchestrator.start(identity()))

    assert result.paths.wpr_etl_path.read_bytes() == b"test ETL raw bytes"
    assert result.paths.etw_normalized_path.is_file()
    assert result.paths.clock_sync_path.is_file()
    assert result.paths.stutter_candidates_path.is_file()
    assert result.wpr_quality is not None and result.wpr_quality.status == "stopped"
    assert result.etw_correlation is not None
    assert result.etw_correlation.status == "partial"
    assert result.etw_correlation.candidates[0].confidence == "low"
    assert result.etw_correlation.candidates[0].status == "coverage_unverified"
    assert result.etw_correlation.candidates[0].supporting_evidence
    assert result.etw_correlation.candidates[0].counter_evidence == ()
    assert "retained ETL time range is unknown" in " ".join(
        result.etw_correlation.candidates[0].unavailable_data
    )
    normalized_record = json.loads(result.paths.etw_normalized_path.read_text(encoding="utf-8").splitlines()[0])
    assert normalized_record["source_artifact_sha256"] == result.wpr_quality.etl_sha256
    manifest = result.platform_manifest
    assert manifest is not None
    wpr_artifact = next(item for item in manifest.artifacts if item.source == "wpr")
    assert wpr_artifact.role == "raw_capture"
    assert wpr_artifact.size_bytes == len(b"test ETL raw bytes")
    assert wpr_artifact.sha256 == hashlib.sha256(b"test ETL raw bytes").hexdigest()


def test_etl_analysis_failure_does_not_block_existing_frame_time_result(tmp_path: Path) -> None:
    class FailingEtlAnalysisService:
        def __init__(self, _store) -> None:
            pass

        def analyze_export(self, *_args, **_kwargs):
            raise RuntimeError("simulated optional ETL analysis failure")

    platform_store = FilesystemArtifactStore(tmp_path / "platform")
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        LiveFakeCollector(),
        platform_store=platform_store,
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=FakeWprCollector(),  # type: ignore[arg-type]
        etw_adapter=FakeTraceProcessingAdapter(),  # type: ignore[arg-type]
        etl_analysis_service=FailingEtlAnalysisService(platform_store),  # type: ignore[arg-type]
    )

    result = orchestrator.stop(orchestrator.start(identity()))

    assert result.etl_analysis is not None
    assert result.etl_analysis.status == "failed"
    assert result.etl_analysis.reason_code == "analysis_failed"
    assert result.frame_time_view is not None
    assert result.platform_reanalysis is not None


def test_stopping_status_write_failure_still_stops_owned_collectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class CountingWprCollector(FakeWprCollector):
        stop_calls = 0

        def stop(self, handle: WprCaptureHandle, etl_path: Path) -> WprCaptureQuality:
            self.stop_calls += 1
            return super().stop(handle, etl_path)

    collector = FakeCollector()
    wpr_collector = CountingWprCollector()
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        collector,
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=wpr_collector,  # type: ignore[arg-type]
    )
    handle = orchestrator.start(identity())
    original_write_json = orchestrator.store.write_json
    failed_once = False

    def fail_stopping_status_once(path: Path, value: dict[str, object]) -> None:
        nonlocal failed_once
        if path == handle.paths.status_path and value.get("state") == "stopping" and not failed_once:
            failed_once = True
            raise OSError("simulated full disk")
        original_write_json(path, value)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestrator.store, "write_json", fail_stopping_status_once)

    with pytest.raises(SessionError, match="停止前の状態を保存できません"):
        orchestrator.stop(handle)

    assert failed_once
    assert collector.stop_calls == 1
    assert wpr_collector.stop_calls == 1
    assert handle.paths.wpr_etl_path.is_file()
    assert handle.state == "failed"
    assert orchestrator.active_session is None
    assert json.loads(handle.paths.status_path.read_text(encoding="utf-8"))["state"] == "failed"


def test_stop_failure_keeps_status_and_wpr_cleanup_errors_in_failure_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingCollector(FakeCollector):
        def stop(self, handle: CaptureHandle, timeout_seconds: float = 10.0) -> CaptureArtifact:
            assert self.started is handle
            self.stop_calls += 1
            raise RuntimeError("collector stop failed")

    class FailingWprCollector(FakeWprCollector):
        stop_calls = 0

        def stop(self, handle: WprCaptureHandle, etl_path: Path) -> WprCaptureQuality:
            self.stop_calls += 1
            raise RuntimeError("WPR stop failed")

    collector = FailingCollector()
    wpr_collector = FailingWprCollector()
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        collector,
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=wpr_collector,  # type: ignore[arg-type]
    )
    handle = orchestrator.start(identity())
    original_write_json = orchestrator.store.write_json
    failed_once = False

    def fail_stopping_status_once(path: Path, value: dict[str, object]) -> None:
        nonlocal failed_once
        if path == handle.paths.status_path and value.get("state") == "stopping" and not failed_once:
            failed_once = True
            raise OSError("simulated full disk")
        original_write_json(path, value)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestrator.store, "write_json", fail_stopping_status_once)

    with pytest.raises(SessionError, match="collector stop failed") as error:
        orchestrator.stop(handle)

    assert "stopping状態の保存失敗" in str(error.value)
    assert "WPR停止失敗" in str(error.value)
    assert collector.stop_calls == 1
    assert wpr_collector.stop_calls == 1
    assert handle.state == "failed"
    assert orchestrator.active_session is None
    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert "collector stop failed" in status["error"]["message"]
    assert "stopping状態の保存失敗" in status["error"]["message"]
    assert manifest["diagnostics"]["stop_error"].startswith("WPR停止処理で例外")


def test_wpr_recovery_deferral_is_persisted_and_warned(tmp_path: Path) -> None:
    wpr_collector = FakeWprCollector()
    wpr_collector.recovery_outcomes = (
        WprRecoveryOutcome("old-session", "PerfLens-0123456789abcdef0123456789abcdef", "owner_identity_unavailable"),
    )
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        FakeProvider(),
        LiveFakeCollector(),
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=wpr_collector,  # type: ignore[arg-type]
        etw_adapter=FakeTraceProcessingAdapter(),  # type: ignore[arg-type]
    )

    result = orchestrator.stop(orchestrator.start(identity()))
    manifest = json.loads(result.paths.manifest_path.read_text(encoding="utf-8"))
    status = json.loads(result.paths.status_path.read_text(encoding="utf-8"))
    analysis = json.loads(result.paths.analysis_path.read_text(encoding="utf-8"))

    assert any("自動回収を見送りました" in warning for warning in result.warnings)
    assert manifest["diagnostics"]["recovery_outcomes"][0]["status"] == "owner_identity_unavailable"
    assert status["diagnostics"]["recovery_outcomes"][0]["session_id"] == "old-session"
    assert any("自動回収を見送りました" in warning for warning in analysis["warnings"])


def test_wpr_unavailable_does_not_fail_presentmon_session(tmp_path: Path) -> None:
    class UnavailableWprCollector:
        def start(
            self, _session_id: str, *, cleanup_etl_path: Path | None = None,
            ownership_record_path: Path | None = None,
        ) -> WprCaptureHandle:
            return WprCaptureHandle(
                "PerfLens-12345678", Path("StutterLight.wprp"), "", False, "access_denied",
                "permission denied", None, 3.0, None, (),
            )

        def stop(self, handle: WprCaptureHandle, _etl_path: Path) -> WprCaptureQuality:
            return WprCaptureQuality(
                "access_denied", False, False, handle.instance_name, "StutterLight.wprp", None,
                "memory_circular", 256, 128, 32 * 1024 * 1024, 3.0, None, None, None,
                None, None, "unknown", "permission denied",
            )

    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), FakeCollector(),
        capture_preset=CapturePreset("stutter_light", "Stutter Light", diagnostics_mode="stutter_light"),
        wpr_collector=UnavailableWprCollector(),  # type: ignore[arg-type]
    )

    result = orchestrator.stop(orchestrator.start(identity()))

    assert result.analysis.summary.frame_count > 0
    assert result.wpr_quality is not None and result.wpr_quality.status == "access_denied"
    assert result.etw_correlation is not None
    assert result.etw_correlation.status in {"source_unavailable", "insufficient_synchronization"}
    assert any("WPR/ETW診断を利用できません" in item for item in result.warnings)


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


def test_session_completes_when_ai_prompt_generation_fails(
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

    result = orchestrator.stop(handle)

    assert any("AI詳細分析文を作成できませんでした" in warning for warning in result.warnings)
    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert manifest["state"] == "completed"
    assert status["state"] == "completed"
    assert manifest["artifact"]["output_path"] == "capture.csv"
    assert handle.paths.analysis_path.is_file()
    analysis_document = json.loads(handle.paths.analysis_path.read_text(encoding="utf-8"))
    assert any("AI詳細分析文" in warning for warning in analysis_document["warnings"])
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


def test_presentmon_event_loss_is_a_capture_warning(tmp_path: Path) -> None:
    quality = LiveCaptureQuality(
        status="available",
        rows_seen=100,
        valid_timing_rows=100,
        invalid_timing_rows=0,
        candidates_retained=0,
        candidates_dropped=0,
        first_sample_qpc=1,
        timing_column="FrameTime",
        qpc_column="CPUStartQPC",
        process_column="ProcessID",
        presentmon_events_lost=45924,
        presentmon_event_loss_status="reported_by_presentmon_stderr",
    )
    now = datetime.now(timezone.utc)
    artifact = CaptureArtifact(
        output_path=tmp_path / "capture.csv",
        returncode=0,
        started_at=now,
        ended_at=now,
        live_quality=quality,
    )

    warnings = _artifact_warnings(artifact)

    assert any("45,924件" in item and "一部欠落" in item for item in warnings)


def test_wpr_stop_retry_success_is_not_reported_as_unavailable() -> None:
    quality = SimpleNamespace(status="stopped_after_retry")

    warnings = _diagnostic_warnings(quality, None, None, None)  # type: ignore[arg-type]

    assert warnings == ()


@pytest.mark.skipif(os.name != "posix", reason="POSIX default roots need POSIX pathlib")
def test_posix_default_roots_use_xdg_data_home(monkeypatch, tmp_path: Path) -> None:
    import perflens.session as session_module

    monkeypatch.setattr(session_module.os, "name", "posix")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    assert default_session_root() == tmp_path / "PerfLens" / "sessions"
    assert default_platform_root() == tmp_path / "PerfLens" / "platform"


def test_session_completes_when_ai_prompt_write_fails(
    tmp_path: Path, monkeypatch
) -> None:
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), FakeCollector()
    )
    original = orchestrator.store.write_text

    def failing_write(path: Path, value: str) -> None:
        if path.name == "ai_analysis_prompt.md":
            raise OSError("disk full")
        original(path, value)

    monkeypatch.setattr(orchestrator.store, "write_text", failing_write)
    handle = orchestrator.start(identity())

    result = orchestrator.stop(handle)

    assert any("AI詳細分析文を保存できませんでした" in warning for warning in result.warnings)
    assert json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))["state"] == "completed"
    assert handle.paths.analysis_path.is_file()
    assert not handle.paths.ai_prompt_path.exists()


def test_session_records_window_title_display_name_and_frame_generation(tmp_path: Path) -> None:
    from perflens.processes import ProcessIdentity

    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), FakeCollector())
    identity = ProcessIdentity(
        4242,
        "Client-Win64-Shipping.exe",
        "F:\\Games\\Wuthering Waves Game\\Client\\Binaries\\Win64\\Client-Win64-Shipping.exe",
        None,
    )
    handle = orchestrator.start(identity, frame_generation="on", window_title="Wuthering Waves")
    result = orchestrator.stop(handle)

    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert manifest["process"]["window_title"] == "Wuthering Waves"
    assert manifest["process"]["display_name"] == "Wuthering Waves Game"
    assert manifest["capture"]["frame_generation"] == "on"
    status = json.loads(handle.paths.status_path.read_text(encoding="utf-8"))
    assert status["process"]["display_name"] == "Wuthering Waves Game"
    assert result.paths.capture_path.is_file()


def test_session_rejects_invalid_frame_generation(tmp_path: Path) -> None:
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), FakeCollector())

    with pytest.raises(SessionError, match="frame_generation"):
        orchestrator.start(identity(), frame_generation="maybe")


def test_session_normalizes_window_title_instead_of_failing(tmp_path: Path) -> None:
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), FakeCollector())
    handle = orchestrator.start(identity(), window_title="   ")
    result = orchestrator.stop(handle)

    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert "window_title" not in manifest["process"]
    assert result.paths.capture_path.is_file()

    long_title = "W" * 600
    handle = orchestrator.start(identity(), window_title=long_title)
    orchestrator.stop(handle)
    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert manifest["process"]["window_title"] == "W" * 512


def test_session_caps_display_name_length(tmp_path: Path) -> None:
    from perflens.processes import ProcessIdentity

    long_dir = "D" * 200
    orchestrator = SessionOrchestrator(tmp_path / "sessions", FakeProvider(), FakeCollector())
    identity = ProcessIdentity(1, "game.exe", f"F:\\{long_dir}\\game.exe", None)
    handle = orchestrator.start(identity)
    orchestrator.stop(handle)

    manifest = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["process"]["display_name"]) <= 128


def test_trimmed_session_matches_history_and_uses_one_analysis(tmp_path, monkeypatch):
    from perflens.analysis import AnalysisPipeline
    from perflens.csv_reader import CsvReader
    from perflens.qml_bridge import _read_manifest_run, _read_session
    from perflens.reanalysis import ReanalysisService

    source = tmp_path / "capture.csv"
    source.write_text("ProcessID,CPUStartQPC,MsBetweenPresents\n" + "".join(
        f"{identity().pid},{i * 100},{100 if i in (0, 1200, 2000) else 10}\n"
        for i in range(2001)
    ))
    store = FilesystemArtifactStore(tmp_path / "platform")
    monkeypatch.setattr("perflens.session.default_platform_root", lambda: store.root)
    counts = []
    for cls, name in ((AnalysisPipeline, "run"), (CsvReader, "read_stream")):
        original = getattr(cls, name)

        def counted(*args, method=original, **kwargs):
            counts.append(method.__name__)
            return method(*args, **kwargs)

        monkeypatch.setattr(cls, name, counted)
    orchestrator = SessionOrchestrator(
        tmp_path / "sessions", FakeProvider(), LiveFakeCollector(source), platform_store=store
    )
    result = orchestrator.stop(orchestrator.start(identity(), edge_trim_seconds=5))
    assert counts == ["read_stream", "run"]
    assert result.analysis.summary.frame_count == 1001
    assert result.platform_reanalysis is not None, result.warnings
    assert result.frame_time_view.total_samples == 1001
    assert [p.sample_index for p in result.frame_time_view.points if p.stutter_candidate] == [700]
    manifest = result.platform_manifest
    reopened = ReanalysisService(store).analyze(manifest.run.run_id)
    assert reopened.dataset == result.platform_reanalysis.dataset
    assert reopened.report == result.platform_reanalysis.report
    initial = _read_session(result)
    history = _read_manifest_run(manifest)
    for key in ("sample_count", "average_fps", "one_percent_low", "stutter_count", "duration_text"):
        assert history.summary[key] == initial.summary[key]
    assert history.window == initial.window
    assert result.paths.capture_path.read_bytes() == source.read_bytes()
