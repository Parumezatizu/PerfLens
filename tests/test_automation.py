from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.artifact_store import RunManifest
from perflens.automation import (
    AutomationError,
    CapturePreset,
    ThresholdRule,
    build_run_export,
    builtin_capture_presets,
    evaluate_threshold_rules,
    get_capture_preset,
    load_capture_preset,
    load_threshold_rules,
    write_json_export,
)
from perflens.domain import (
    AnalysisReport,
    Artifact,
    DerivedMetric,
    Environment,
    Event,
    Machine,
    NormalizedDataset,
    Run,
    Sample,
)
from perflens.reanalysis import ReanalysisResult


def _result() -> ReanalysisResult:
    run_id = "run:automation"
    artifact = Artifact(
        "artifact:raw",
        run_id,
        "raw_capture",
        "presentmon",
        "artifacts/raw.bin",
        "text/csv",
    )
    run = Run(
        run_id,
        state="analyzed",
        started_at=datetime(2026, 9, 8, 1, 2, tzinfo=timezone.utc),
        ended_at=datetime(2026, 9, 8, 1, 3, tzinfo=timezone.utc),
        environment_id="env:game",
        machine_id="machine:1",
        artifact_ids=(artifact.artifact_id,),
    )
    environment = Environment("env:game", "APEX", "1.0", settings={"preset": "high"})
    machine = Machine("machine:1", "windows", "CPU", "GPU", 16 * 1024**3, "Windows", "11")
    manifest = RunManifest("2", run, (artifact,), environment, machine)
    sample = Sample("sample:1", run_id, 0, values={"frame_time": 20.0}, units={"frame_time": "ms"})
    dataset = NormalizedDataset(run_id, samples=(sample,), source_artifact_ids=(artifact.artifact_id,))
    event = Event("event:stutter", run_id, "stutter_candidate", 0, attributes={"frame_index": "0"}, derived=True)
    report = AnalysisReport(
        run_id,
        (
            DerivedMetric("metric:fps", run_id, "average_fps", 45.0, "fps", "run", "1"),
            DerivedMetric("metric:p95", run_id, "frame_time_p95_ms", 25.0, "ms", "run", "1"),
        ),
        (event,),
        limitations=("CPU telemetry unavailable",),
    )
    return ReanalysisResult(manifest, dataset, report)


def test_builtin_and_custom_capture_presets_are_deterministic(tmp_path: Path) -> None:
    assert tuple(item.preset_id for item in builtin_capture_presets()) == ("standard", "compatibility")
    assert get_capture_preset("compatibility").v2_metrics is False
    path = tmp_path / "preset.json"
    path.write_text(
        json.dumps(
            {
                "preset_id": "custom",
                "label": "Custom",
                "v2_metrics": False,
                "terminate_on_process_exit": True,
            }
        ),
        encoding="utf-8",
    )

    assert load_capture_preset(path) == CapturePreset("custom", "Custom", False, True)


def test_threshold_rules_trigger_clear_and_explicitly_unavailable() -> None:
    report = _result().report
    evaluations = evaluate_threshold_rules(
        report,
        (
            ThresholdRule("low-fps", "average_fps", "lt", 60, "warning"),
            ThresholdRule("high-p95", "frame_time_p95_ms", "gt", 30, "info"),
            ThresholdRule("missing", "gpu_busy_percent", "gte", 90, "critical"),
        ),
    )

    assert [item.status for item in evaluations] == ["triggered", "clear", "unavailable"]
    assert evaluations[0].observed_value == 45.0


def test_threshold_rule_loader_rejects_duplicates_and_commands(tmp_path: Path) -> None:
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text(
        json.dumps(
            {
                "rules": [
                    {"rule_id": "same", "metric_key": "fps", "operator": "lt", "threshold": 60},
                    {"rule_id": "same", "metric_key": "p95", "operator": "gt", "threshold": 30},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(AutomationError):
        load_threshold_rules(duplicate)

    command = tmp_path / "command.json"
    command.write_text(
        json.dumps(
            {
                "rules": [
                    {
                        "rule_id": "x",
                        "metric_key": "fps",
                        "operator": "lt",
                        "threshold": 60,
                        "command": "whoami",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(AutomationError):
        load_threshold_rules(command)


def test_run_export_is_bounded_raw_free_and_atomic(tmp_path: Path) -> None:
    result = _result()
    rules = (ThresholdRule("low-fps", "average_fps", "lt", 60),)
    payload = build_run_export(result, rules=rules)
    path = write_json_export(tmp_path / "nested" / "summary.json", payload)
    encoded = path.read_text(encoding="utf-8")
    loaded = json.loads(encoded)

    assert loaded["raw"]["raw_bytes_embedded"] is False
    assert loaded["normalization"]["sample_count"] == 1
    assert loaded["analysis"]["metrics"][0]["key"] == "average_fps"
    assert loaded["threshold_rules"][0]["status"] == "triggered"
    assert "capture.csv" not in encoded
    assert "whoami" not in encoded

    symlink = tmp_path / "symlink.json"
    try:
        symlink.symlink_to(path)
    except OSError:
        pytest.skip("symlink作成権限がありません")
    with pytest.raises(AutomationError):
        write_json_export(symlink, payload)
    with pytest.raises(AutomationError):
        write_json_export(
            tmp_path / "platform" / "summary.json",
            payload,
            protected_roots=(tmp_path / "platform",),
        )
