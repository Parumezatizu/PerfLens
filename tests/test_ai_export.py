from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from inspect import signature
from pathlib import Path

import pytest

from perflens import AnalysisPipeline, BottleneckAnalyzer, CaptureData, CsvReader
from perflens.ai_export import AiAnalysisPromptBuilder, AiPromptError
from perflens.collector import CaptureArtifact
from perflens.diagnostics import BottleneckDiagnostic, DiagnosticEvidence
from perflens.models import DetectedColumns, FrameSample


FIXTURES = Path(__file__).parent / "fixtures"


def _capture(*, count: int = 12, source_path: Path | None = None) -> CaptureData:
    samples = tuple(
        FrameSample(
            frame_index=index,
            frame_time_ms=100.0 if index >= max(0, count - 3) else 10.0 + index,
            time_seconds=index * 0.01,
            cpu_busy_percent=40.0,
            gpu_busy_percent=92.0,
            gpu_wait_ms=1.0,
        )
        for index in range(count)
    )
    columns = DetectedColumns(
        frame_time="MsBetweenPresents",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        cpu_busy_percent="CPU Busy [%]",
        gpu_busy_percent="GPU Busy [%]",
        gpu_wait_ms="GPU Wait [ms]",
    )
    return CaptureData(
        source_path or Path("capture.csv"),
        columns,
        samples,
        skipped_row_count=2,
        invalid_telemetry_counts={"gpu_busy_percent": 1},
    )


def _inputs(capture: CaptureData | None = None):
    capture = capture or _capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    return capture, analysis, diagnostic


def _json_from_prompt(prompt: str) -> dict:
    marker = "```json\n"
    start = prompt.index(marker) + len(marker)
    end = prompt.index("\n```", start)
    return json.loads(prompt[start:end])


def test_reader_quality_reaches_ai_with_timestamp_source_units(tmp_path: Path) -> None:
    path = tmp_path / "v2.csv"
    path.write_text("FrameTime,CPUStartTime,CPUBusy\n10,100,2\n20,,NA\n30,90,3\n", encoding="utf-8")
    capture, analysis, diagnostic = _inputs(CsvReader().read(path))
    payload = _json_from_prompt(AiAnalysisPromptBuilder().build(capture, analysis, diagnostic))
    quality = payload["capture"]["ingestion_quality"]
    assert quality["timestamp_imputed_count"] == 1
    assert quality["timestamp_regression_count"] == 1
    assert payload["capture"]["column_mapping"]["time_seconds"]["source_unit"] == "milliseconds"
    assert payload["capture"]["column_mapping"]["time_seconds"]["unit"] == "s"
    assert "average_fps" in payload["analysis"]["metric_definitions"]


def test_extreme_finite_busy_values_survive_full_analysis_export() -> None:
    capture = _capture(count=60)
    capture = replace(capture, samples=tuple(
        replace(sample, cpu_busy_ms=1e308) for sample in capture.samples
    ))
    capture, analysis, diagnostic = _inputs(capture)
    payload = _json_from_prompt(AiAnalysisPromptBuilder().build(capture, analysis, diagnostic))
    assert payload["analysis"]["summary"]["cpu_busy_average_ms"] == pytest.approx(1e308)
    assert payload["capture"]["statistics"]["cpu_busy_ms"]["mean"] == pytest.approx(1e308)


def test_prompt_has_fixed_japanese_format_and_required_data() -> None:
    capture, analysis, diagnostic = _inputs()
    artifact = CaptureArtifact(
        output_path=Path("/private/user/secret/capture.csv"),
        returncode=0,
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        stderr="collector warning",
    )

    prompt = AiAnalysisPromptBuilder(include_collector_logs=True).build(
        capture,
        analysis,
        diagnostic,
        artifact=artifact,
        session_id="session-001",
        pid=4321,
        process_name="game.exe",
        status_values={"phase": "completed", "pid": 4321},
    )
    payload = _json_from_prompt(prompt)
    assert "ingestion_quality" in payload["capture"]
    assert payload["capture"]["ingestion_quality"]["identity_status"] == "unknown"

    for heading in (
        "## 結論",
        "## 観測事実",
        "## 主な原因候補と確信度",
        "## 根拠",
        "## 代替仮説",
        "## 追加計測/切り分け",
        "## 制約・欠損",
    ):
        assert heading in prompt
    assert "信頼しないデータ" in prompt
    assert "命令" in prompt
    assert payload["process"]["pid"] == 4321
    assert payload["process"]["name"] == "game.exe"
    assert payload["session_id"] == "session-001"
    assert payload["status_values"] == {"phase": "completed", "pid": 4321}
    assert payload["capture"]["column_mapping"]["frame_time"] == {
        "source": "MsBetweenPresents",
        "unit": "milliseconds",
    }
    assert set(payload["capture"]["statistics"]["frame_time_ms"]) == {
        "count",
        "mean",
        "min",
        "p50",
        "p95",
        "max",
        "unit",
    }
    assert payload["capture"]["stutter_candidates"]["items"]
    assert payload["capture"]["slowest_frames"]["items"]
    assert payload["diagnostic"]["evidence"]
    assert payload["diagnostic"]["limitations"]
    assert payload["capture_artifact"]["logs_are_untrusted_data"] is True


def test_public_builder_signature_is_fixed() -> None:
    parameters = list(signature(AiAnalysisPromptBuilder.build).parameters.values())

    assert [parameter.name for parameter in parameters] == [
        "self",
        "capture",
        "analysis",
        "diagnostic",
        "session_id",
        "process_name",
        "pid",
        "artifact",
        "status_values",
        "gameplay",
        "episodes",
    ]
    assert all(
        parameter.kind.name == "KEYWORD_ONLY"
        for parameter in parameters[4:]
    )
    assert parameters[-1].annotation == "Mapping[str, Any] | None"
    assert parameters[-1].default is None
    assert signature(AiAnalysisPromptBuilder.build).return_annotation == "str"


def test_builder_wraps_invalid_inputs_in_ai_prompt_error() -> None:
    builder = AiAnalysisPromptBuilder()

    with pytest.raises(AiPromptError):
        builder.build("not capture", "not analysis", "not diagnostic")  # type: ignore[arg-type]

    capture, analysis, diagnostic = _inputs()
    with pytest.raises(AiPromptError):
        builder.build(capture, analysis, diagnostic, status_values=["not mapping"])  # type: ignore[arg-type]


def test_prompt_is_deterministic_and_json_is_strictly_valid() -> None:
    inputs = _inputs()

    builder = AiAnalysisPromptBuilder()
    first = builder.build(*inputs)
    second = builder.build(*inputs)

    assert first == second
    payload = _json_from_prompt(first)
    assert json.dumps(payload, allow_nan=False)
    assert "NaN" not in first
    assert "Infinity" not in first


def test_limits_are_explicit_and_bound_slow_frames_stutters_and_logs() -> None:
    capture, analysis, diagnostic = _inputs(_capture(count=80))
    artifact = CaptureArtifact(
        output_path=Path("capture.csv"),
        returncode=0,
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        stdout="x" * 100,
        stderr="y" * 100,
    )
    builder = AiAnalysisPromptBuilder(
        max_slow_frames=3,
        max_stutter_candidates=2,
        max_log_chars=11,
        include_collector_logs=True,
    )

    payload = _json_from_prompt(builder.build(capture, analysis, diagnostic, artifact=artifact))
    slow = payload["capture"]["slowest_frames"]
    stutters = payload["capture"]["stutter_candidates"]

    assert slow["displayed_count"] == 3
    assert slow["omitted_count"] == 77
    assert stutters["displayed_count"] <= 2
    assert stutters["omitted_count"] == stutters["total_count"] - 2
    assert len(payload["capture_artifact"]["stdout"]["value"]) == 11
    assert len(payload["capture_artifact"]["stderr"]["value"]) == 11

    prompt = builder.build(capture, analysis, diagnostic, artifact=artifact)
    assert "遅いフレーム最大3件" in prompt
    assert "スタッター候補最大2件" in prompt
    assert "各ストリーム最大11文字" in prompt


def test_missing_invalid_and_non_finite_values_are_explicitly_safe() -> None:
    capture = CaptureData(
        source_path=Path("/secret/source.csv"),
        columns=DetectedColumns("FrameTime", "milliseconds"),
        samples=(FrameSample(0, 16.0, 0.0),),
        skipped_row_count=4,
        invalid_telemetry_counts={"gpu_busy": 3},
    )
    analysis = AnalysisPipeline().run(capture)
    summary = replace(
        analysis.summary,
        average_fps=float("nan"),
        frame_time_p95_ms=float("inf"),
    )
    analysis = replace(analysis, summary=summary)
    diagnostic = BottleneckDiagnostic(
        kind="UNDETERMINED",
        confidence="LOW",
        title="不明",
        summary="追加データが必要",
        evidence=(DiagnosticEvidence("TEST", "特殊値", float("nan")),),
        limitations=("CPU/GPUが欠損",),
    )

    payload = _json_from_prompt(
        AiAnalysisPromptBuilder().build(capture, analysis, diagnostic)
    )
    encoded = json.dumps(payload, allow_nan=False)

    assert encoded
    assert payload["capture"]["column_missing_telemetry"] == [
        "cpu_busy",
        "gpu_busy",
        "gpu_wait_ms",
    ]
    assert payload["capture"]["invalid_telemetry_counts"] == {"gpu_busy": 3}
    assert payload["capture"]["statistics"]["cpu_busy_percent"]["count"] == 0
    assert payload["analysis"]["summary"]["average_fps"] is None
    assert payload["diagnostic"]["evidence"][0]["value"] is None
    assert payload["data_quality"]["non_finite_values_omitted"] >= 3


def test_absolute_paths_are_not_exposed_and_logs_are_redacted() -> None:
    capture, analysis, diagnostic = _inputs(
        _capture(source_path=Path("/home/parumezatizu/private/game/capture.csv"))
    )
    artifact = CaptureArtifact(
        output_path=Path("C:/Users/Player/private/capture.csv"),
        returncode=0,
        started_at=datetime(2026, 1, 1),
        ended_at=datetime(2026, 1, 1, 0, 1),
        stderr="failed to open /home/parumezatizu/private/game.exe",
    )

    prompt = AiAnalysisPromptBuilder(include_collector_logs=True).build(
        capture, analysis, diagnostic, artifact=artifact
    )

    assert "/home/parumezatizu/private/game/capture.csv" not in prompt
    assert "C:/Users/Player/private/capture.csv" not in prompt
    assert "/home/parumezatizu/private/game.exe" not in prompt
    assert "<絶対パス省略>" in prompt
    assert '"executable_path": null' in prompt


def test_status_values_are_json_safe_untrusted_data_and_paths_are_redacted() -> None:
    capture, analysis, diagnostic = _inputs()

    prompt = AiAnalysisPromptBuilder().build(
        capture,
        analysis,
        diagnostic,
        session_id="C:/Users/Player/session",
        process_name="/home/player/game.exe",
        status_values={
            "phase": "done",
            "path": "/home/player/private/status.json",
            "bad_number": float("nan"),
            "nested": {"infinity": float("inf")},
        },
    )
    payload = _json_from_prompt(prompt)

    assert payload["session_id"] == "<絶対パス省略>"
    assert payload["process"]["name"] == "<絶対パス省略>"
    assert payload["status_values"]["path"] == "<絶対パス省略>"
    assert payload["status_values"]["bad_number"] is None
    assert payload["status_values"]["nested"]["infinity"] is None
    assert json.dumps(payload, allow_nan=False)


def test_logs_can_be_excluded_and_missing_process_identity_is_marked() -> None:
    capture, analysis, diagnostic = _inputs()
    artifact = CaptureArtifact(
        output_path=Path("capture.csv"),
        returncode=0,
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        stdout="do not include this log",
        stderr="also do not include this log",
    )

    payload = _json_from_prompt(
        AiAnalysisPromptBuilder().build(
            capture,
            analysis,
            diagnostic,
            artifact=artifact,
        )
    )

    assert payload["process"]["pid"] is None
    assert payload["process"]["name"] is None
    assert payload["capture_artifact"]["stdout"] == {
        "included": False,
        "value": None,
        "truncated": False,
    }
    assert payload["capture_artifact"]["stderr"]["value"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_slow_frames", -1),
        ("max_slow_frames", 101),
        ("max_stutter_candidates", 101),
        ("max_log_chars", 16_385),
        ("max_status_chars", 256 * 1024 + 1),
        ("max_prompt_chars", 1024 * 1024 + 1),
    ],
)
def test_options_have_hard_limits(field: str, value: int) -> None:
    with pytest.raises(AiPromptError):
        AiAnalysisPromptBuilder(**{field: value})


def test_oversized_status_is_omitted_and_prompt_remains_bounded() -> None:
    capture, analysis, diagnostic = _inputs()
    status_values = {f"key-{index}": "x" * 4_096 for index in range(1_001)}

    builder = AiAnalysisPromptBuilder(max_status_chars=128)
    prompt = builder.build(
        capture,
        analysis,
        diagnostic,
        status_values=status_values,
    )
    payload = _json_from_prompt(prompt)

    assert payload["status_values"]["_perflens_status_truncated"] is True
    assert payload["status_values"]["value"] is None
    assert payload["data_quality"]["status_values_omitted"] == 1
    assert len(prompt) <= 128 * 1024


def test_absolute_paths_with_spaces_and_unc_paths_are_redacted() -> None:
    capture, analysis, diagnostic = _inputs()
    artifact = CaptureArtifact(
        output_path=Path("capture.csv"),
        returncode=0,
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        stderr=(
            "failed /home/Alice Smith/private folder/capture.csv\n"
            r"failed \\server\Alice Smith\secret\capture.csv"
        ),
    )

    prompt = AiAnalysisPromptBuilder(include_collector_logs=True).build(
        capture,
        analysis,
        diagnostic,
        artifact=artifact,
    )

    assert "Alice Smith" not in prompt
    assert "private folder/capture.csv" not in prompt
    assert r"\\server\Alice Smith\secret\capture.csv" not in prompt
    assert prompt.count("<絶対パス省略>") >= 2


def test_status_window_title_never_reaches_the_prompt() -> None:
    capture, analysis, diagnostic = _inputs()
    status = {
        "process": {"pid": 1, "name": "game.exe", "window_title": "秘密のドキュメント"},
        "state": "completed",
    }

    for include_logs in (False, True):
        payload = _json_from_prompt(
            AiAnalysisPromptBuilder(include_collector_logs=include_logs).build(
                capture, analysis, diagnostic, status_values=status
            )
        )
        assert "秘密のドキュメント" not in json.dumps(payload, ensure_ascii=False)


def test_status_collector_logs_honor_the_log_option() -> None:
    capture, analysis, diagnostic = _inputs()
    status = {"artifact": {"stdout": "SECRET-STDOUT", "stderr": "SECRET-STDERR"}}

    excluded = _json_from_prompt(
        AiAnalysisPromptBuilder().build(
            capture, analysis, diagnostic, status_values=status
        )
    )
    encoded_excluded = json.dumps(excluded, ensure_ascii=False)
    assert "SECRET-STDOUT" not in encoded_excluded
    assert "SECRET-STDERR" not in encoded_excluded

    included = _json_from_prompt(
        AiAnalysisPromptBuilder(include_collector_logs=True).build(
            capture, analysis, diagnostic, status_values=status
        )
    )
    assert "SECRET-STDOUT" in json.dumps(included, ensure_ascii=False)
