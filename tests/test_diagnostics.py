from pathlib import Path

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


def test_ms_only_presentmon_v2_is_provisional_and_explains_limits() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon_v2.csv")

    diagnostic = BottleneckAnalyzer().analyze(capture)

    assert diagnostic.kind == "GPU"
    assert diagnostic.confidence == "LOW"
    assert {"GPU_BUSY_FRAME_RATIO", "GPU_WAIT_FRAME_RATIO", "MS_ONLY_PROVISIONAL"} <= _codes(
        diagnostic
    )
    assert any("使用率" in limitation for limitation in diagnostic.limitations)
    assert any("重なり" in limitation for limitation in diagnostic.limitations)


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


def test_diagnostic_evidence_is_frozen_and_slots_based() -> None:
    evidence = DiagnosticEvidence("TEST", "test")

    assert not hasattr(evidence, "__dict__")
    with pytest.raises(AttributeError):
        evidence.code = "CHANGED"  # type: ignore[misc]
