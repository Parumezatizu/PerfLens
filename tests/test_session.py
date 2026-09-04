from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.collector import CaptureArtifact, CaptureHandle, CaptureRequest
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

    result = orchestrator.stop(handle)

    assert result.paths.capture_path.is_file()
    assert result.paths.analysis_path.is_file()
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
    assert analysis_document["diagnostic"]["kind"] == "GPU"
    assert analysis_document["warnings"] == []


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
