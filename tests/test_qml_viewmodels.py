"""Unit tests for QML view models (headless, no Qt required)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest


def _result(size: int = 300):
    from perflens import AnalysisPipeline, BottleneckAnalyzer, CaptureData
    from perflens.models import DetectedColumns, FrameSample
    from perflens.presentation import build_presentation

    samples = tuple(
        FrameSample(index, 16.6 if index % 10 else 120.0, index * 0.016, 30.0, 50.0, 1.0)
        for index in range(size)
    )
    columns = DetectedColumns(
        frame_time="FrameTime",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        cpu_busy_percent="CPU Busy [%]",
        gpu_busy_percent="GPU Busy [%]",
        gpu_wait_ms="GPU Wait [ms]",
    )
    capture = CaptureData(Path("capture.csv"), columns, samples)
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    return capture, analysis, build_presentation(capture, analysis, diagnostic)


def test_results_summary_formats_headlines() -> None:
    from perflens.qml_viewmodels import results_summary

    _, _, presentation = _result()
    summary = results_summary(presentation)
    assert summary == {
        "average_fps": f"{presentation.metrics[0].display} FPS",
        "one_percent_low": f"{presentation.metrics[1].display} FPS",
        "p95_ms": f"{presentation.metrics[2].display} ms",
    }
    assert set(results_summary(replace(presentation, metrics=())).values()) == {"—"}


def test_chart_slices_before_lod_and_bounds_markers() -> None:
    from perflens.qml_viewmodels import ChartSeries

    capture, analysis, presentation = _result(10_000)
    series = ChartSeries(capture, analysis)
    overview = series.window(*series.bounds())
    assert len(overview.xs) <= 2000
    assert max(overview.ys) == max(sample.frame_time_ms for sample in capture.samples)
    assert 0 < len(overview.spikes_x) <= 500
    assert set(zip(overview.spikes_x, overview.spikes_y)) <= {
        (item.time_seconds, item.frame_time_ms) for item in analysis.stutter_candidates
    }

    zoomed = series.window(10.0, 11.0)
    assert list(zip(zoomed.xs, zoomed.ys)) == [
        (sample.time_seconds, sample.frame_time_ms)
        for sample in capture.samples if 10.0 <= sample.time_seconds <= 11.0
    ]
    assert set(zoomed.xs) - {point.time_seconds for point in presentation.points}
    assert zoomed.spikes_x == [
        candidate.time_seconds
        for candidate in analysis.stutter_candidates if 10.0 <= candidate.time_seconds <= 11.0
    ]


def test_chart_sorts_timestamps_but_uses_only_analysis_candidates() -> None:
    from perflens.qml_viewmodels import ChartSeries

    capture, analysis, _ = _result()
    capture = replace(capture, samples=tuple(
        replace(sample, time_seconds=capture.samples[-1 - index].time_seconds)
        for index, sample in enumerate(capture.samples)
    ))
    series = ChartSeries(capture, replace(analysis, stutter_candidates=()))
    window = series.window(*series.bounds())
    assert window.xs == sorted(window.xs)
    assert max(window.ys) == 120.0
    assert window.spikes_x == []


def test_zoom_keeps_pointer_anchor_and_clamps_at_capture_edges() -> None:
    from perflens.qml_viewmodels import ChartSeries

    capture, analysis, _ = _result()
    series = ChartSeries(capture, analysis)
    assert series.zoom_bounds(1.0, 3.0, 0.25, 0.5) == pytest.approx((1.25, 2.25))
    assert series.zoom_bounds(0.0, 2.0, 0.0, 2.0) == pytest.approx((0.0, 4.0))
    assert series.zoom_bounds(1.0, 3.0, 0.5, 100.0) == series.bounds()
    assert series.zoom_bounds(1.0, 3.0, 0.5, 1e-15) == pytest.approx((1.975, 2.025))


def test_lod_includes_last_bucket_and_spans_flat_sections() -> None:
    from perflens.qml_lod import decimate_min_max

    times = [float(i) for i in range(10_099)]
    values = [8.0] * len(times)
    values[-1] = 400.0
    xs, ys = decimate_min_max(times, values, 2_000, finite=True)
    assert xs[:2] == [0.0, 9.0]
    assert (xs[-1], ys[-1]) == (times[-1], 400.0)
