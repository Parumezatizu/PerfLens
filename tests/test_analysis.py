from pathlib import Path

import pytest

from perflens import (
    AnalysisPipeline,
    AnalysisSummary,
    CaptureData,
    CsvReader,
    DetectedColumns,
    FrameSample,
)


FIXTURES = Path(__file__).parent / "fixtures"


def test_pipeline_calculates_metrics_stutters_and_gpu_bottleneck() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon.csv")
    result = AnalysisPipeline().run(capture)

    assert result.summary.average_fps == pytest.approx(1000 / 24.5)
    assert result.summary.frame_time_p50_ms == 16.5
    assert result.summary.frame_time_p95_ms == pytest.approx(45.05)
    assert result.summary.frame_time_p99_ms == pytest.approx(49.01)
    assert result.summary.one_percent_low_fps == 20.0
    assert result.summary.zero_one_percent_low_fps == 20.0
    assert result.summary.bottleneck == "GPU"
    assert [candidate.frame_index for candidate in result.stutter_candidates] == [3]
    assert result.missing_telemetry == ()


def test_pipeline_reports_presentmon_busy_durations_separately() -> None:
    result = AnalysisPipeline().run(CsvReader().read(FIXTURES / "presentmon_official.csv"))

    assert result.summary.cpu_busy_average_ms == 5.5
    assert result.summary.gpu_busy_average_ms == 14.5
    assert result.summary.cpu_busy_average_percent == 43.0
    assert result.summary.gpu_busy_average_percent == 92.0
    assert result.missing_telemetry == ()


def test_v2_busy_durations_do_not_imply_utilization_bottleneck() -> None:
    result = AnalysisPipeline().run(CsvReader().read(FIXTURES / "presentmon_v2.csv"))

    assert result.summary.cpu_busy_average_ms == 5.5
    assert result.summary.gpu_busy_average_ms == 14.5
    assert result.summary.cpu_busy_average_percent is None
    assert result.summary.gpu_busy_average_percent is None
    assert result.summary.gpu_wait_average_ms == 13.5
    assert result.summary.bottleneck == "UNDETERMINED"


def test_busy_duration_alone_satisfies_logical_telemetry(tmp_path: Path) -> None:
    path = tmp_path / "duration-only.csv"
    path.write_text(
        "MsBetweenPresents,MsCPUBusy,MsGPUBusy,MsGPUWait\n16,5,14,1\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(path)
    result = AnalysisPipeline().run(capture)

    assert capture.columns.missing_telemetry == ()
    assert result.missing_telemetry == ()


def test_low_fps_uses_average_of_slowest_ceil_fraction() -> None:
    samples = tuple(
        FrameSample(index, 100.0 if index == 99 else 10.0, index * 0.01)
        for index in range(100)
    )
    capture = CaptureData(
        Path("synthetic.csv"), DetectedColumns("FrameTime", "milliseconds"), samples
    )

    summary = AnalysisPipeline().run(capture).summary
    assert summary.one_percent_low_fps == 10.0
    assert summary.zero_one_percent_low_fps == 10.0
    assert summary.frame_time_p99_ms == pytest.approx(10.9)


def test_pipeline_reports_missing_telemetry() -> None:
    capture = CsvReader().read(FIXTURES / "seconds.csv")
    result = AnalysisPipeline().run(capture)

    assert result.summary.average_fps == 50.0
    assert result.summary.cpu_busy_average_percent is None
    assert result.summary.gpu_busy_average_percent is None
    assert result.summary.gpu_wait_average_ms is None
    assert result.summary.bottleneck == "UNDETERMINED"
    assert result.missing_telemetry == (
        "cpu_busy",
        "gpu_busy",
        "gpu_wait_ms",
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("frame_time_ms", 0.0),
        ("frame_time_ms", -1.0),
        ("frame_time_ms", float("nan")),
        ("time_seconds", -1.0),
        ("time_seconds", float("inf")),
        ("cpu_busy_ms", -1.0),
        ("gpu_wait_ms", float("nan")),
        ("cpu_busy_percent", 101.0),
        ("gpu_busy_percent", -1.0),
    ],
)
def test_frame_sample_rejects_invalid_canonical_values(field: str, value: float) -> None:
    arguments = {"frame_index": 0, "frame_time_ms": 16.0, "time_seconds": 0.0}
    arguments[field] = value

    with pytest.raises(ValueError, match=field):
        FrameSample(**arguments)


def test_pipeline_revalidates_canonical_samples() -> None:
    sample = FrameSample(0, 16.0, 0.0)
    object.__setattr__(sample, "frame_time_ms", 0.0)
    capture = CaptureData(
        Path("invalid.csv"), DetectedColumns("FrameTime", "milliseconds"), (sample,)
    )

    with pytest.raises(ValueError, match="frame_time_ms"):
        AnalysisPipeline().run(capture)


def test_pipeline_rejects_non_finite_derived_fps() -> None:
    capture = CaptureData(
        Path("tiny.csv"),
        DetectedColumns("FrameTime", "milliseconds"),
        (FrameSample(0, 5e-324, 0.0),),
    )

    with pytest.raises(ValueError, match="有限のFPS"):
        AnalysisPipeline().run(capture)


def test_canonical_models_preserve_initial_positional_argument_order() -> None:
    columns = DetectedColumns(
        "FrameTime", "milliseconds", "Time", "CPU Percent", "GPU Percent", "GPU Wait"
    )
    sample = FrameSample(0, 16.0, 0.0, 40.0, 90.0, 2.0)

    assert columns.cpu_busy_percent == "CPU Percent"
    assert columns.gpu_busy_percent == "GPU Percent"
    assert columns.gpu_wait_ms == "GPU Wait"
    assert columns.cpu_busy_ms is None
    assert columns.gpu_busy_ms is None
    assert sample.cpu_busy_percent == 40.0
    assert sample.gpu_busy_percent == 90.0
    assert sample.gpu_wait_ms == 2.0
    assert sample.cpu_busy_ms is None
    assert sample.gpu_busy_ms is None


def test_analysis_summary_preserves_initial_positional_argument_order() -> None:
    summary = AnalysisSummary(
        60.0,
        16.0,
        20.0,
        30.0,
        45.0,
        30.0,
        70.0,
        95.0,
        2.0,
        "GPU",
        32.0,
        1000,
        3,
    )

    assert summary.cpu_busy_average_percent == 70.0
    assert summary.gpu_busy_average_percent == 95.0
    assert summary.gpu_wait_average_ms == 2.0
    assert summary.bottleneck == "GPU"
    assert summary.stutter_threshold_ms == 32.0
    assert summary.frame_count == 1000
    assert summary.skipped_row_count == 3
    assert summary.cpu_busy_average_ms is None
    assert summary.gpu_busy_average_ms is None


def test_large_finite_telemetry_mean_does_not_overflow() -> None:
    capture = CaptureData(
        Path("synthetic.csv"), DetectedColumns("FrameTime", "milliseconds"),
        tuple(FrameSample(i, 16, i * 0.016, cpu_busy_ms=1e308, gpu_busy_ms=1e308,
                          gpu_wait_ms=1e308) for i in range(60)),
    )
    summary = AnalysisPipeline().run(capture).summary
    assert summary.cpu_busy_average_ms == 1e308
    assert summary.gpu_busy_average_ms == 1e308
    assert summary.gpu_wait_average_ms == 1e308


def test_stutter_threshold_overflow_is_explicit() -> None:
    capture = CaptureData(
        Path("synthetic.csv"), DetectedColumns("FrameTime", "milliseconds"),
        (FrameSample(0, 1e308, 0),),
    )
    with pytest.raises(ValueError, match="有限.*閾値"):
        AnalysisPipeline().run(capture)


def test_large_finite_frame_mean_and_low_fps() -> None:
    import math
    from dataclasses import asdict

    capture = CaptureData(
        Path("synthetic.csv"), DetectedColumns("FrameTime", "milliseconds"),
        tuple(FrameSample(i, 8e307, 0) for i in range(200)),
    )
    summary = AnalysisPipeline().run(capture).summary
    assert summary.average_fps == pytest.approx(1.25e-305, rel=1e-12, abs=0)
    assert summary.one_percent_low_fps == summary.average_fps
    assert all(math.isfinite(value) for value in asdict(summary).values()
               if isinstance(value, (int, float)))


def test_analysis_reuses_one_sort_and_exposes_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins
    import perflens.analysis as module

    capture = CsvReader().read(FIXTURES / "presentmon.csv")
    calls = []

    def counted_sorted(values, **kwargs):
        calls.append(1)
        return builtins.sorted(values, **kwargs)

    monkeypatch.setattr(module, "sorted", counted_sorted, raising=False)
    result = AnalysisPipeline().run(capture)
    assert len(calls) == 1
    assert result.metadata["frame_time_source"] == "MsBetweenPresents"
    assert result.metadata["frame_time_semantics"] == "present_interval"
    assert result.metadata["frame_time_source_unit"] == "milliseconds"
    assert result.metadata["fps_basis"] == "1000 / mean(frame_time_ms)"
