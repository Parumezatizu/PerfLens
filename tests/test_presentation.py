from __future__ import annotations

import json
from pathlib import Path

import pytest

from perflens.presentation import (
    PresentationError,
    analyze_capture_file,
    build_demo_capture,
    build_demo_presentation,
    build_presentation,
)
from perflens.analysis import AnalysisPipeline
from perflens.diagnostics import BottleneckAnalyzer

FIXTURES = Path(__file__).parent / "fixtures"


def test_demo_presentation_is_complete_and_shareable() -> None:
    presentation = build_demo_presentation()

    assert presentation.total_samples == 1800
    assert presentation.stutter_count >= 1
    assert presentation.confidence_label in {"高", "中", "低"}
    assert [metric.key for metric in presentation.metrics] == [
        "average_fps",
        "one_percent_low",
        "p95",
        "stutters",
    ]
    assert presentation.recommendations
    assert presentation.points
    assert presentation.kind == "sample"

    markdown = presentation.to_markdown()
    assert "# PerfLens 解析レポート" in markdown
    assert "## 次に試すこと" in markdown
    assert "サンプルデータ" in markdown

    payload = json.loads(presentation.to_json())
    assert payload["schema_version"] == 1
    assert payload["total_samples"] == 1800


def test_csv_analysis_produces_the_same_view_model() -> None:
    presentation = analyze_capture_file(FIXTURES / "presentmon_v2.csv")

    assert presentation.kind == "csv"
    assert presentation.total_samples == 2
    assert presentation.path == (FIXTURES / "presentmon_v2.csv").resolve()
    assert presentation.source_label == "presentmon_v2.csv"
    assert presentation.metrics[0].value is not None
    assert presentation.to_dict()["path"] == "presentmon_v2.csv"


def test_csv_analysis_rejects_missing_files(tmp_path: Path) -> None:
    with pytest.raises(PresentationError, match="CSVが見つかりません"):
        analyze_capture_file(tmp_path / "missing.csv")


def test_build_presentation_rejects_empty_capture() -> None:
    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    empty = type(capture)(
        source_path=capture.source_path,
        columns=capture.columns,
        samples=(),
    )

    with pytest.raises(PresentationError, match="フレーム"):
        build_presentation(empty, analysis, diagnostic)


def test_presentation_downsamples_but_keeps_stutter_points() -> None:
    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    presentation = build_presentation(capture, analysis, diagnostic)

    assert presentation.shown_samples <= 800
    assert presentation.total_samples == 1800
    assert any(point.stutter_candidate for point in presentation.points)


def test_presentation_bounds_chart_when_most_frames_are_stutters() -> None:
    from perflens.models import CaptureData, DetectedColumns, FrameSample

    samples = tuple(
        FrameSample(
            frame_index=index,
            frame_time_ms=300.0 if index % 20 < 9 else 10.0,
            time_seconds=index * 0.05,
        )
        for index in range(2000)
    )
    capture = CaptureData(
        source_path=Path("<pathological>"),
        columns=DetectedColumns(frame_time="MsBetweenPresents", frame_time_unit="milliseconds"),
        samples=samples,
    )
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    presentation = build_presentation(capture, analysis, diagnostic)

    assert len(analysis.stutter_candidates) > 800
    assert presentation.shown_samples <= 800
    assert any(point.stutter_candidate for point in presentation.points)


def test_csv_analysis_rejects_oversized_files(monkeypatch, tmp_path: Path) -> None:
    import perflens.presentation as presentation_module

    path = tmp_path / "huge.csv"
    path.write_bytes(b"x" * 32)
    monkeypatch.setattr(presentation_module, "MAX_CSV_BYTES", 16)

    with pytest.raises(PresentationError, match="大きすぎます"):
        analyze_capture_file(path)


def test_markdown_report_omits_absolute_source_path() -> None:
    presentation = analyze_capture_file(FIXTURES / "presentmon_v2.csv")

    report = presentation.to_markdown()

    assert str(FIXTURES) not in report
    assert "presentmon_v2.csv" in report


def test_capture_display_label_prefers_the_application_name(tmp_path: Path) -> None:
    from perflens.presentation import capture_display_label

    csv_path = tmp_path / "pmcap-r5apex_dx12.exe-260822-214519.csv"
    csv_path.write_text(
        "Application,ProcessID,TimeInSeconds,MsBetweenPresents\n"
        "r5apex_dx12.exe,4242,0.00000,16.700\n",
        encoding="utf-8",
    )

    assert capture_display_label(csv_path) == "r5apex_dx12.exe · 2026-08-22 21:45"


def test_capture_display_label_falls_back_to_the_name(tmp_path: Path) -> None:
    from perflens.presentation import capture_display_label

    named = tmp_path / "pmcap-fortnite.exe-251231-235959.csv"
    named.write_text("MsBetweenPresents\n16.7\n", encoding="utf-8")
    assert capture_display_label(named) == "fortnite.exe · 2025-12-31 23:59"

    plain = tmp_path / "random.csv"
    plain.write_text("MsBetweenPresents\n16.7\n", encoding="utf-8")
    assert capture_display_label(plain) == "random.csv"
