from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from perflens.activity import (
    FOREGROUND_BACKGROUND,
    LOADING_LIKE_STALL,
    LOW_POWER_STABLE_FPS,
    ActivityInterval,
    activity_intervals_from_json,
    filter_capture_activity,
)
from perflens.artifact_store import FilesystemArtifactStore
from perflens.foreground import (
    ForegroundInterval,
    ForegroundMonitor,
    ForegroundTimeline,
    build_foreground_timeline,
)
from perflens.models import CaptureData, DetectedColumns, FrameSample
from perflens.processes import ProcessIdentity


def _capture(segments: list[tuple[float, float, float | None, float | None]]) -> CaptureData:
    """Build frames from (seconds, frame_ms, gpu_busy_ms, cpu_busy_ms)."""

    samples: list[FrameSample] = []
    time_seconds = 0.0
    for seconds, frame_ms, gpu_ms, cpu_ms in segments:
        count = max(1, round(seconds * 1000.0 / frame_ms))
        for _ in range(count):
            samples.append(
                FrameSample(
                    frame_index=len(samples),
                    frame_time_ms=frame_ms,
                    time_seconds=time_seconds,
                    gpu_busy_ms=gpu_ms,
                    cpu_busy_ms=cpu_ms if cpu_ms is not None else frame_ms * 0.5,
                )
            )
            time_seconds += frame_ms / 1000.0
    columns = DetectedColumns(
        frame_time="MsBetweenPresents",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        gpu_busy_ms="MsGPUBusy",
        cpu_busy_ms="MsCPUBusy",
    )
    return CaptureData(Path("synthetic.csv"), columns, tuple(samples))


def test_low_power_stable_fps_segment_is_excluded_but_gameplay_remains() -> None:
    capture = _capture([
        (2.0, 16.0, 14.0, 10.0),   # GPU ~88%, gameplay
        (3.0, 33.33, 8.0, 5.0),    # GPU ~24%, stable waiting screen
        (2.0, 16.0, 14.0, 10.0),   # gameplay again
    ])

    result = filter_capture_activity(capture)

    assert result.report.applied is True
    assert result.report.excluded_frame_count > 50
    assert result.report.included_frame_count == len(result.capture.samples)
    assert result.report.included_frame_count < len(capture.samples)
    assert any(item.basis == LOW_POWER_STABLE_FPS for item in result.report.intervals)
    assert "元のCSV" in result.report.note
    excluded_start = result.report.intervals[0].start_seconds
    excluded_end = result.report.intervals[0].end_seconds
    assert excluded_start <= 2.0 + 0.05
    assert excluded_end >= 4.95
    # Raw capture object is untouched.
    assert len(capture.samples) == len(result.capture.samples) + result.report.excluded_frame_count
    assert all(
        not (excluded_start <= sample.time_seconds <= excluded_end)
        for sample in result.capture.samples
    )


def test_high_gpu_stable_capped_gameplay_is_not_excluded() -> None:
    # Mirrors the 144 Hz capture with ~70% GPU busy and high CPUBusy.
    capture = _capture([(4.0, 6.94, 4.9, 6.8)])

    result = filter_capture_activity(capture)

    assert result.report.applied is False
    assert result.report.intervals == ()
    assert result.capture is capture


def test_low_power_but_jittery_frame_times_are_not_excluded() -> None:
    samples: list[FrameSample] = []
    time_seconds = 0.0
    for index in range(300):
        frame_ms = 16.0 if index % 2 == 0 else 34.0
        samples.append(
            FrameSample(
                frame_index=index,
                frame_time_ms=frame_ms,
                time_seconds=time_seconds,
                gpu_busy_ms=6.0,
                cpu_busy_ms=5.0,
            )
        )
        time_seconds += frame_ms / 1000.0
    capture = CaptureData(
        Path("jitter.csv"),
        DetectedColumns(
            frame_time="MsBetweenPresents",
            frame_time_unit="milliseconds",
            gpu_busy_ms="MsGPUBusy",
            cpu_busy_ms="MsCPUBusy",
        ),
        tuple(samples),
    )

    result = filter_capture_activity(capture)

    assert result.report.applied is False
    assert result.report.intervals == ()


def test_filter_falls_back_when_candidate_intervals_cover_every_frame() -> None:
    capture = _capture([(3.0, 33.33, 8.0, 5.0)])

    result = filter_capture_activity(capture)

    assert result.report.applied is False
    assert result.report.candidate_frame_count == len(capture.samples)
    assert result.report.excluded_frame_count == 0
    assert result.report.included_frame_count == len(capture.samples)
    assert result.capture is capture
    assert "全フレーム" in result.report.note


def test_foreground_background_interval_excludes_matching_frames_with_padding() -> None:
    capture = _capture([(10.0, 10.0, 9.0, 5.0)])  # high GPU: only foreground matters
    timeline = ForegroundTimeline(
        target_pid=4321,
        supported=True,
        sample_interval_ms=200,
        intervals=(
            ForegroundInterval(3000, 5000, "background", 999, False),
        ),
    )

    result = filter_capture_activity(
        capture,
        foreground_timeline=timeline,
        first_frame_qpc=0,
        qpc_frequency=1000,
    )

    assert result.report.applied is True
    interval = result.report.intervals[0]
    assert interval.basis == FOREGROUND_BACKGROUND
    assert abs(interval.start_seconds - 2.8) < 1e-9
    assert abs(interval.end_seconds - 5.0) < 1e-9
    assert all(
        not (interval.start_seconds <= sample.time_seconds <= interval.end_seconds)
        for sample in result.capture.samples
    )
    assert len(capture.samples) - len(result.capture.samples) == interval.frame_count


def test_initial_background_interval_starts_at_capture_start() -> None:
    capture = _capture([(5.0, 10.0, 9.0, 5.0)])
    timeline = ForegroundTimeline(
        target_pid=4321,
        supported=True,
        sample_interval_ms=200,
        intervals=(
            ForegroundInterval(2000, 4000, "background", 999, True),
        ),
    )

    result = filter_capture_activity(
        capture,
        foreground_timeline=timeline,
        first_frame_qpc=0,
        qpc_frequency=1000,
    )

    assert result.report.applied is True
    interval = result.report.intervals[0]
    assert interval.start_seconds == 0.0
    assert interval.end_seconds == 4.0
    assert result.capture.samples[0].time_seconds >= 4.0


def test_loading_like_stall_near_waiting_screen_is_excluded() -> None:
    capture = _capture([
        (1.0, 16.0, 14.0, 10.0),   # gameplay
        (2.5, 33.33, 8.0, 5.0),    # waiting/loading screen
        (0.0, 500.0, 10.0, 500.0), # one long loading frame (CPU busy high)
        (2.5, 33.33, 8.0, 5.0),    # waiting/loading screen
        (1.0, 16.0, 14.0, 10.0),   # gameplay
    ])

    result = filter_capture_activity(capture)

    assert result.report.applied is True
    bases = {basis for item in result.report.intervals for basis in item.basis.split("+")}
    assert LOADING_LIKE_STALL in bases
    kept_times = [sample.time_seconds for sample in result.capture.samples]
    stall_time = next(
        sample.time_seconds for sample in capture.samples if sample.frame_time_ms == 500.0
    )
    assert all(abs(time - stall_time) > 1e-9 for time in kept_times)
    assert any(sample.frame_time_ms == 16.0 for sample in result.capture.samples)


def test_stored_intervals_are_applied_without_recomputing() -> None:
    capture = _capture([(4.0, 10.0, 9.0, 5.0)])
    stored = (ActivityInterval(1.0, 2.0, FOREGROUND_BACKGROUND, "stored"),)

    result = filter_capture_activity(capture, stored_intervals=stored)

    assert result.report.applied is True
    assert result.report.intervals[0].basis == FOREGROUND_BACKGROUND
    assert abs(result.report.intervals[0].start_seconds - 1.0) < 1e-9
    expected = sum(
        1 for sample in capture.samples if 1.0 <= sample.time_seconds <= 2.0
    )
    assert result.report.excluded_frame_count == expected


def test_activity_intervals_from_json_validates_applied_payload() -> None:
    interval = ActivityInterval(1.0, 2.0, FOREGROUND_BACKGROUND, "detail")
    payload = {
        "applied": True,
        "intervals": [interval.to_json()],
    }

    parsed = activity_intervals_from_json(payload)

    assert parsed == (ActivityInterval(1.0, 2.0, FOREGROUND_BACKGROUND, "detail"),)
    assert activity_intervals_from_json({"applied": False, "intervals": [interval.to_json()]}) is None
    assert activity_intervals_from_json({"applied": True, "intervals": [{"start_seconds": 2, "end_seconds": 1}]}) is None
    assert activity_intervals_from_json(None) is None


def test_build_foreground_timeline_collapses_observations() -> None:
    timeline = build_foreground_timeline(
        4321,
        [
            (100, "foreground", 4321),
            (200, "background", 111),
            (300, "background", 222),
            (400, "foreground", 4321),
        ],
        supported=True,
        sample_interval_ms=200,
    )

    assert timeline.observation_count == 4
    assert [(item.state, item.start_qpc, item.end_qpc) for item in timeline.intervals] == [
        ("foreground", 100, 200),
        ("background", 200, 400),
        ("foreground", 400, 400),
    ]
    assert timeline.intervals[1].foreground_pid == 222
    assert timeline.intervals[1].initially_background is False


def test_foreground_monitor_is_explicitly_unsupported_off_windows() -> None:
    monitor = ForegroundMonitor(4321, platform_name="posix")
    monitor.start()
    timeline = monitor.stop()

    assert timeline.supported is False
    assert timeline.reason == "unsupported_platform"
    assert timeline.intervals == ()


def test_csv_analysis_applies_activity_filter_and_reports_warning(tmp_path: Path) -> None:
    from perflens.presentation import analyze_capture_file_with_data

    path = tmp_path / "capture.csv"
    rows = ["ProcessID,TimeInSeconds,MsBetweenPresents,MsCPUBusy,MsGPUBusy"]
    time_seconds = 0.0
    for index in range(500):
        if 150 <= index < 350:
            frame_ms, gpu_ms = 33.33, 8.0
        else:
            frame_ms, gpu_ms = 16.0, 14.0
        rows.append(f"4321,{time_seconds:.6f},{frame_ms},{frame_ms * 0.5},{gpu_ms}")
        time_seconds += frame_ms / 1000.0
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    presentation, capture, analysis = analyze_capture_file_with_data(path)

    assert len(capture.samples) < 500
    assert analysis.summary.frame_count == len(capture.samples)
    assert any("除外" in warning for warning in presentation.warnings)
    assert presentation.total_samples == len(capture.samples)


class _Provider:
    def list_candidates(self, include_low_confidence: bool = False):
        return ()

    def validate_identity(self, identity: ProcessIdentity) -> bool:
        return identity.pid > 0


class _Collector:
    def __init__(self, row_count: int = 1000) -> None:
        self.row_count = row_count
        self.started = None

    def start(self, request):
        from perflens.collector import CaptureHandle

        self.started = CaptureHandle(request, datetime.now(timezone.utc), object())
        return self.started

    def stop(self, handle, timeout_seconds: float = 10.0):
        from perflens.collector import CaptureArtifact, LiveCaptureQuality

        assert handle is self.started
        rows = ["ProcessID,CPUStartQPC,MsBetweenPresents,MsCPUBusy,MsGPUBusy,MsGPUWait"]
        for index in range(self.row_count):
            rows.append(f"4321,{index * 10},10,5,8,0.5")
        handle.request.output_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        return CaptureArtifact(
            output_path=handle.request.output_path,
            returncode=0,
            started_at=handle.started_at,
            ended_at=datetime.now(timezone.utc),
            qpc_frequency=1000,
            live_quality=LiveCaptureQuality(
                status="available",
                rows_seen=self.row_count,
                valid_timing_rows=self.row_count,
                invalid_timing_rows=0,
                candidates_retained=0,
                candidates_dropped=0,
                first_sample_qpc=0,
                timing_column="MsBetweenPresents",
                qpc_column="CPUStartQPC",
                process_column="ProcessID",
            ),
        )


class _Monitor:
    def __init__(self, target_pid: int) -> None:
        self.target_pid = target_pid
        self.started = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> ForegroundTimeline:
        return ForegroundTimeline(
            target_pid=self.target_pid,
            supported=True,
            sample_interval_ms=200,
            qpc_frequency=1000,
            observation_count=2,
            intervals=(
                ForegroundInterval(3000, 5000, "background", 999, False),
            ),
        )


def test_session_persists_foreground_timeline_and_excludes_background_frames(
    tmp_path: Path, monkeypatch
) -> None:
    from perflens.qml_bridge import _read_manifest_run, _read_session
    from perflens.reanalysis import ReanalysisService
    from perflens.session import SessionOrchestrator

    identity = ProcessIdentity(
        pid=4321,
        name="game.exe",
        executable_path=r"C:\Games\game.exe",
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    store = FilesystemArtifactStore(tmp_path / "platform")
    monkeypatch.setattr("perflens.session.default_platform_root", lambda: store.root)
    monitors: list[_Monitor] = []

    def factory(pid: int) -> _Monitor:
        monitor = _Monitor(pid)
        monitors.append(monitor)
        return monitor

    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        _Provider(),
        _Collector(),
        platform_store=store,
        foreground_monitor_factory=factory,
    )
    handle = orchestrator.start(identity)
    assert monitors and monitors[0].started is True
    result = orchestrator.stop(handle)

    assert result.activity_filter is not None
    assert result.activity_filter.applied is True
    assert result.activity_filter.intervals[0].basis == FOREGROUND_BACKGROUND
    assert result.analysis.summary.frame_count == len(result.capture.samples)
    assert len(result.capture.samples) == 779
    assert any("除外" in warning for warning in result.warnings)
    assert handle.paths.foreground_timeline_path.is_file()
    timeline = json.loads(handle.paths.foreground_timeline_path.read_text(encoding="utf-8"))
    assert timeline["supported"] is True
    assert timeline["intervals"][0]["state"] == "background"

    analysis_payload = json.loads(handle.paths.analysis_path.read_text(encoding="utf-8"))
    assert analysis_payload["activity_filter"]["applied"] is True
    assert analysis_payload["foreground_timeline_path"] == "foreground_timeline.json"
    manifest_payload = json.loads(handle.paths.manifest_path.read_text(encoding="utf-8"))
    assert manifest_payload["activity_filter"]["applied"] is True
    assert manifest_payload["analysis"]["foreground_timeline_path"] == "foreground_timeline.json"

    # Raw CSV is untouched: header + all rows remain on disk.
    assert len(handle.paths.capture_path.read_text(encoding="utf-8").splitlines()) == 1001

    assert result.platform_manifest is not None
    reopened = ReanalysisService(store).analyze(result.platform_manifest.run.run_id)
    assert len(reopened.dataset.samples) == 779
    assert reopened.report == result.platform_reanalysis.report
    initial = _read_session(result)
    history = _read_manifest_run(result.platform_manifest)
    for key in ("sample_count", "average_fps", "one_percent_low", "stutter_count"):
        assert history.summary[key] == initial.summary[key]
