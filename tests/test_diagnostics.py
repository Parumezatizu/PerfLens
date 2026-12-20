from pathlib import Path
import math
from dataclasses import replace

import pytest

from perflens import CaptureData, DetectedColumns, FrameSample
from perflens.csv_reader import CsvReader
from perflens.diagnostics import (
    BottleneckAnalyzer,
    DiagnosticEvidence,
)


FIXTURES = Path(__file__).parent / "fixtures"


def _capture(
    *,
    count: int = 60,
    frame_times: list[float] | None = None,
    cpu_percent: float | None = None,
    gpu_percent: float | None = None,
    cpu_busy_ms: float | None = None,
    gpu_busy_ms: float | None = None,
    gpu_wait_ms: float | None = None,
) -> CaptureData:
    durations = frame_times or [16.0] * count
    samples = tuple(
        FrameSample(
            frame_index=index,
            frame_time_ms=frame_time,
            time_seconds=index * frame_time / 1000.0,
            cpu_busy_percent=cpu_percent,
            gpu_busy_percent=gpu_percent,
            cpu_busy_ms=cpu_busy_ms,
            gpu_busy_ms=gpu_busy_ms,
            gpu_wait_ms=gpu_wait_ms,
        )
        for index, frame_time in enumerate(durations)
    )
    columns = DetectedColumns(
        frame_time="MsBetweenPresents",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        cpu_busy_percent="CPU Busy [%]" if cpu_percent is not None else None,
        gpu_busy_percent="GPU Busy [%]" if gpu_percent is not None else None,
        gpu_wait_ms="GPU Wait [ms]" if gpu_wait_ms is not None else None,
        cpu_busy_ms="MsCPUBusy" if cpu_busy_ms is not None else None,
        gpu_busy_ms="MsGPUBusy" if gpu_busy_ms is not None else None,
    )
    return CaptureData(Path("synthetic.csv"), columns, samples)


def _codes(diagnostic) -> set[str]:
    return {item.code for item in diagnostic.evidence}


@pytest.mark.parametrize(
    ("cpu_percent", "gpu_percent", "expected_kind"),
    [
        (90.0, 40.0, "CPU"),
        (40.0, 95.0, "GPU"),
        (90.0, 95.0, "MIXED"),
    ],
)
def test_percent_metrics_drive_cpu_gpu_and_mixed_diagnoses(
    cpu_percent: float,
    gpu_percent: float,
    expected_kind: str,
) -> None:
    diagnostic = BottleneckAnalyzer().analyze(
        _capture(cpu_percent=cpu_percent, gpu_percent=gpu_percent)
    )

    assert diagnostic.kind == expected_kind
    assert diagnostic.confidence == "HIGH"
    codes = _codes(diagnostic)
    assert ("CPU_PERCENT_HIGH" in codes) is (cpu_percent >= 85.0)
    assert ("GPU_PERCENT_HIGH" in codes) is (gpu_percent >= 90.0)


def test_busy_time_drives_the_diagnosis_and_explains_limits() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon_v2.csv")

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert diagnostic.confidence == "LOW"
    assert {"GPU_BUSY_FRAME_RATIO", "GPU_WAIT_FRAME_RATIO", "BUSY_TIME_PRIMARY"} <= _codes(
        diagnostic
    )
    assert any("使用率" in limitation for limitation in diagnostic.limitations)
    assert any("重なり" in limitation for limitation in diagnostic.limitations)


def test_busy_time_overrides_conflicting_percentages() -> None:
    capture = _capture(
        cpu_percent=95.0, gpu_percent=20.0,
        cpu_busy_ms=3.0, gpu_busy_ms=15.0,
    )

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert "BUSY_TIME_PRIMARY" in _codes(diagnostic)
    assert any("優先" in limitation for limitation in diagnostic.limitations)


def test_low_busy_time_does_not_fall_back_to_percentages() -> None:
    capture = _capture(
        cpu_percent=95.0, gpu_percent=95.0,
        cpu_busy_ms=2.0, gpu_busy_ms=2.0,
    )

    diagnostic = BottleneckAnalyzer().analyze(capture)

    # Busy time is the primary signal: both sides have headroom even though
    # utilization percentages look high, so this is an FPS-limit pattern.
    assert diagnostic.kind == "FPS_LIMIT"
    assert diagnostic.confidence == "MEDIUM"
    assert "CPU_GPU_HEADROOM" in _codes(diagnostic)
    assert any("80%未満" in limitation for limitation in diagnostic.limitations)
    assert any("使用率(%)が高くても" in limitation for limitation in diagnostic.limitations)


def test_both_busy_times_have_headroom_classifies_fps_limit() -> None:
    capture = _capture(count=60, cpu_busy_ms=4.0, gpu_busy_ms=5.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "FPS_LIMIT"
    assert diagnostic.confidence == "MEDIUM"
    assert diagnostic.title == "FPS上限が定められている可能性"
    assert "FPS上限" in diagnostic.summary
    assert "CPU_GPU_HEADROOM" in _codes(diagnostic)
    assert any("V-Sync" in limitation for limitation in diagnostic.limitations)


def test_both_percentages_have_headroom_classifies_fps_limit_without_busy_time() -> None:
    capture = _capture(count=60, cpu_percent=30.0, gpu_percent=40.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "FPS_LIMIT"
    assert diagnostic.confidence == "MEDIUM"
    assert "CPU_GPU_HEADROOM" in _codes(diagnostic)
    assert any("V-Sync" in limitation for limitation in diagnostic.limitations)


def test_pacing_signal_takes_priority_over_fps_limit_but_records_headroom() -> None:
    frame_times = [16.0] * 55 + [50.0] * 5
    capture = _capture(
        frame_times=frame_times, cpu_busy_ms=4.0, gpu_busy_ms=5.0
    )

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "FRAME_PACING"
    assert "CPU_GPU_HEADROOM" in _codes(diagnostic)


def test_busy_time_can_reach_high_confidence_with_enough_frames() -> None:
    capture = _capture(count=60, cpu_busy_ms=3.0, gpu_busy_ms=15.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert diagnostic.confidence == "HIGH"


def test_frame_pacing_is_reported_when_cpu_gpu_evidence_is_missing() -> None:
    frame_times = [16.0] * 55 + [50.0] * 5
    diagnostic = BottleneckAnalyzer().analyze(_capture(frame_times=frame_times))

    assert diagnostic.kind == "FRAME_PACING"
    assert diagnostic.confidence == "MEDIUM"
    assert {"STUTTER_CANDIDATES", "P95_P50_FRAME_TIME"} <= _codes(diagnostic)
    assert "MISSING_TELEMETRY" in _codes(diagnostic)


def test_strong_gpu_evidence_takes_priority_over_frame_pacing() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon.csv")

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert "GPU_PERCENT_HIGH" in _codes(diagnostic)
    assert "STUTTER_CANDIDATES" in _codes(diagnostic)
    assert any("フレームペーシング" in limitation for limitation in diagnostic.limitations)


def test_missing_telemetry_does_not_create_a_root_cause() -> None:
    capture = CsvReader().read(FIXTURES / "seconds.csv")

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "UNDETERMINED"
    assert diagnostic.confidence == "LOW"
    assert "MISSING_TELEMETRY" in _codes(diagnostic)


def test_short_capture_lowers_confidence_even_with_strong_percent() -> None:
    capture = _capture(count=3, cpu_percent=95.0, gpu_percent=20.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "CPU"
    assert diagnostic.confidence == "LOW"
    assert any("短く" in limitation for limitation in diagnostic.limitations)


def test_empty_capture_is_rejected() -> None:
    capture = CaptureData(
        source_path=Path("empty.csv"),
        columns=DetectedColumns("FrameTime", "milliseconds"),
        samples=(),
    )

    with pytest.raises(ValueError, match="フレーム"):
        BottleneckAnalyzer().analyze(capture)


@pytest.mark.parametrize("gpu_busy_ms", [None, 2.0])
def test_gpu_wait_without_cpu_busy_does_not_identify_cpu(gpu_busy_ms) -> None:
    capture = _capture(gpu_wait_ms=15.0, gpu_busy_ms=gpu_busy_ms)
    diagnostic = BottleneckAnalyzer().analyze(capture)
    assert diagnostic.kind == "UNDETERMINED"
    assert "GPU_WAIT_FRAME_RATIO" in _codes(diagnostic)


def test_overflowing_busy_ratio_is_not_hardware_evidence() -> None:
    capture = _capture(frame_times=[0.01] * 60, gpu_busy_ms=1e308)
    # Use an ordinary summary to isolate the diagnostics' numeric boundary.
    from perflens import AnalysisPipeline
    analysis = AnalysisPipeline().run(_capture(frame_times=[0.01] * 60))
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    assert diagnostic.kind == "UNDETERMINED"
    assert all(item.value is None or math.isfinite(item.value) for item in diagnostic.evidence)
    assert any("数値範囲" in message for message in diagnostic.limitations)


def test_sparse_percent_observations_lower_confidence() -> None:
    capture = _capture(count=600, cpu_percent=20.0, gpu_percent=99.0)
    capture = replace(capture, samples=tuple(
        sample if index < 60 else replace(sample, cpu_busy_percent=None, gpu_busy_percent=None)
        for index, sample in enumerate(capture.samples)
    ))
    assert BottleneckAnalyzer().analyze(capture).confidence == "LOW"


def test_mixed_streams_never_identify_a_hardware_bottleneck() -> None:
    capture = _capture(gpu_percent=99.0)
    capture = replace(capture, quality=replace(capture.quality, identity_status="mixed_swap_chains", mixed_swap_chain=True))
    from perflens import AnalysisPipeline
    assert AnalysisPipeline().run(capture).summary.bottleneck == "UNDETERMINED"
    diagnostic = BottleneckAnalyzer().analyze(capture)
    assert diagnostic.kind == "UNDETERMINED"
    assert diagnostic.confidence == "LOW"
    assert "描画ストリーム" in diagnostic.limitations[0]


def test_diagnostic_evidence_is_frozen_and_slots_based() -> None:
    evidence = DiagnosticEvidence("TEST", "test")

    assert not hasattr(evidence, "__dict__")
    with pytest.raises(AttributeError):
        evidence.code = "CHANGED"  # type: ignore[misc]


def test_fg_alternation_detector_matches_measured_behavior() -> None:
    from perflens.diagnostics import (
        detect_frame_generation_alternation,
        frame_generation_consistency_note,
    )

    assert detect_frame_generation_alternation([9.0, 5.0] * 100)[0] is True
    assert detect_frame_generation_alternation([9.0] * 130 + [9.1] * 130)[0] is False
    assert detect_frame_generation_alternation([float("nan")] * 200) == (False, None)
    assert detect_frame_generation_alternation([]) == (False, None)
    assert detect_frame_generation_alternation([None] * 200) == (False, None)
    assert detect_frame_generation_alternation([5.0] * 119) == (False, None)

    assert frame_generation_consistency_note("on", True) is None
    assert frame_generation_consistency_note("off", False) is None
    assert frame_generation_consistency_note("unknown", False) is None
    assert "確認" in (frame_generation_consistency_note("on", False) or "")
    assert "チェック" in (frame_generation_consistency_note("off", True) or "")
    assert "申告" in (frame_generation_consistency_note("unknown", True) or "")


def test_fg_alternation_handles_extreme_finite_values() -> None:
    from perflens.diagnostics import detect_frame_generation_alternation

    detected, lag1 = detect_frame_generation_alternation([1e308, 1.0] * 100)
    assert detected is True
    assert lag1 is not None and lag1 <= -0.10
    # All-constant input carries no alternation information.
    assert detect_frame_generation_alternation([7.0] * 200) == (False, None)


def test_small_busy_gap_lowers_confidence_but_keeps_the_longer_side() -> None:
    capture = _capture(count=60, cpu_busy_ms=12.0, gpu_busy_ms=15.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert diagnostic.confidence == "MEDIUM"
    assert "BUSY_TIME_GAP" in _codes(diagnostic)
    assert any("差が小さく" in limitation for limitation in diagnostic.limitations)


def test_close_busy_time_is_mixed_and_ambiguous() -> None:
    capture = _capture(count=60, cpu_busy_ms=14.0, gpu_busy_ms=15.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "MIXED"
    assert diagnostic.confidence == "MEDIUM"
    assert "BUSY_TIME_GAP" in _codes(diagnostic)
    assert any("差が小さく" in limitation for limitation in diagnostic.limitations)


def test_clear_busy_gap_keeps_high_confidence() -> None:
    capture = _capture(count=60, cpu_busy_ms=10.0, gpu_busy_ms=15.0)

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert diagnostic.confidence == "HIGH"

def test_stable_common_fps_cap_overrides_high_cpu_busy_ratio() -> None:
    capture = _capture(
        count=60,
        frame_times=[6.94] * 60,
        cpu_busy_ms=6.8,
        gpu_busy_ms=4.9,
    )

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "FPS_LIMIT"
    assert diagnostic.confidence == "MEDIUM"
    assert "FPS_LIMIT_PATTERN" in _codes(diagnostic)
    assert any("144" in item.message for item in diagnostic.evidence)
    assert "144Hz/FPS" in diagnostic.summary
    assert "余裕" not in diagnostic.summary
    assert any("CPUBusy" in limitation for limitation in diagnostic.limitations)


def test_jittery_frame_time_near_cap_does_not_override_cpu_busy() -> None:
    capture = _capture(
        count=60,
        frame_times=[6.94] * 55 + [9.0] * 5,
        cpu_busy_ms=6.8,
        gpu_busy_ms=4.9,
    )

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "CPU"
    assert "FPS_LIMIT_PATTERN" not in _codes(diagnostic)
