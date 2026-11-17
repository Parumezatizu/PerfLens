"""Unit tests for QML view models (headless, no Qt required)."""

from __future__ import annotations


def _presentation():
    from perflens import AnalysisPipeline, BottleneckAnalyzer, CaptureData
    from perflens.models import DetectedColumns, FrameSample
    from pathlib import Path

    samples = tuple(
        FrameSample(index, 16.6 if index % 10 else 120.0, index * 0.016, 30.0, 50.0, 1.0)
        for index in range(300)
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
    from perflens.presentation import build_presentation

    return build_presentation(capture, analysis, diagnostic)


def test_results_summary_formats_headlines() -> None:
    from perflens.qml_viewmodels import results_summary

    summary = results_summary(_presentation())
    assert summary["average_fps"] != "—"
    assert summary["one_percent_low"] != "—"
    assert summary["p95_ms"] != "—"


def test_verdict_for_maps_kind() -> None:
    from perflens.qml_viewmodels import verdict_for

    verdict = verdict_for("GPU", "HIGH")
    assert verdict["title"]
    assert verdict["subtitle"]


def test_chart_series_preserves_order_and_spikes() -> None:
    from perflens.qml_viewmodels import chart_series

    series = chart_series(_presentation())
    assert len(series["xs"]) == len(series["ys"]) == len(series["stutter"])
    assert all(b >= a for a, b in zip(series["xs"], series["xs"][1:]))
    assert any(series["stutter"])
