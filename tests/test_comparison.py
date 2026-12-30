from pathlib import Path

import pytest

from perflens.comparison import ComparisonError, ComparisonInput, DeterministicComparisonEngine
from perflens.domain import AnalysisReport, DerivedMetric, Environment, Machine, Run


def _case(
    run_id,
    value,
    *,
    env=None,
    machine=None,
    key="fps",
    unit="fps",
    definition="v1",
    evidence=(),
    event_evidence=(),
):
    env = env or Environment("env:1", "game", application_version="1", graphics_api="DX12", resolution="1920x1080", settings={"quality": "high"})
    machine = machine or Machine("machine:1", "windows", "cpu", "gpu", 16, "Windows", "11", "driver")
    run = Run(run_id, environment_id=env.environment_id, machine_id=machine.machine_id)
    metric = DerivedMetric(
        "metric:" + run_id,
        run_id,
        key,
        value,
        unit,
        "run",
        definition,
        evidence_artifact_ids=evidence,
        evidence_event_ids=event_evidence,
    )
    return ComparisonInput(run, env, machine, AnalysisReport(run_id, (metric,)))


def test_presentmon_style_reports_compare_delta_relative_and_evidence() -> None:
    result = DeterministicComparisonEngine().compare(
        _case("run:a", 100, evidence=("artifact:a",), event_evidence=("event:a",)),
        _case("run:b", 125, evidence=("artifact:b",), event_evidence=("event:b",)),
    )
    metric = result.metrics[0]
    assert result.compatible is True
    assert (metric.delta, metric.relative_delta) == (25.0, 0.25)
    assert metric.baseline_evidence_artifact_ids == ("artifact:a",)
    assert metric.target_evidence_artifact_ids == ("artifact:b",)
    assert metric.baseline_evidence_event_ids == ("event:a",)
    assert metric.target_evidence_event_ids == ("event:b",)


def test_snapshot_and_definition_mismatches_are_warnings() -> None:
    different_machine = Machine("machine:2", "linux")
    result = DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2, machine=different_machine))
    assert not result.compatible
    assert "MACHINE_ID_MISMATCH" in {item.code for item in result.warnings}
    result = DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2, unit="ms"))
    assert len(result.metrics) == 1
    assert result.metrics[0].baseline_unit == "fps"
    assert result.metrics[0].target_unit == "ms"
    assert result.metrics[0].baseline_value == 1
    assert result.metrics[0].target_value == 2
    assert result.metrics[0].delta is None
    assert "METRIC_DEFINITION_MISMATCH" in {item.code for item in result.warnings}


def test_missing_none_zero_and_union_are_deterministic() -> None:
    baseline = _case("run:a", 0, evidence=("a",))
    target = _case("run:b", None, evidence=("b",))
    target = ComparisonInput(target.run, target.environment, target.machine, AnalysisReport("run:b", ()))
    first = DeterministicComparisonEngine().compare(baseline, target)
    second = DeterministicComparisonEngine().compare(baseline, target)
    assert first == second
    assert len(first.metrics) == 1
    assert first.metrics[0].baseline_value == 0
    assert first.metrics[0].target_value is None
    assert first.metrics[0].delta is None
    assert "METRIC_MISSING" in {item.code for item in first.warnings}


def test_environment_difference_and_invalid_inputs() -> None:
    result = DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2, env=Environment("env:2", "other")))
    assert not result.compatible
    assert "ENVIRONMENT_MISMATCH" in {item.code for item in result.warnings}
    with pytest.raises(ComparisonError):
        DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:a", 2))
    with pytest.raises(ComparisonError):
        DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2), metric_keys=())
    with pytest.raises(ComparisonError):
        DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2), metric_keys=("fps", "fps"))
    with pytest.raises(ComparisonError):
        DeterministicComparisonEngine().compare(_case("run:a", 1), _case("run:b", 2), metric_keys=("fps", 1))  # type: ignore[arg-type]
    missing = DeterministicComparisonEngine().compare(
        _case("run:a", 1), _case("run:b", 2), metric_keys=("not_recorded",)
    )
    assert missing.metrics[0].unit == "unknown"
    assert "METRIC_MISSING" in {item.code for item in missing.warnings}

    baseline = _case("run:a", 1)
    with pytest.raises(ComparisonError, match="report"):
        DeterministicComparisonEngine().compare(
            ComparisonInput(baseline.run, baseline.environment, baseline.machine, object()),  # type: ignore[arg-type]
            _case("run:b", 2),
        )


def test_missing_snapshots_warn_but_do_not_block() -> None:
    baseline = _case("run:a", 1)
    target = _case("run:b", 2)
    target = ComparisonInput(target.run, None, None, target.report)
    result = DeterministicComparisonEngine().compare(baseline, target)
    # 2026-11-17 human decision: missing provenance warns instead of
    # refusing; the numbers are still compared (usually the same machine,
    # e.g. own imported CSVs).
    assert result.compatible
    assert {item.code for item in result.warnings} >= {"ENVIRONMENT_MISSING", "MACHINE_MISSING"}
    assert all(not item.blocking for item in result.warnings)


def test_empty_reports_are_not_reported_as_compatible() -> None:
    baseline = _case("run:a", 1)
    target = _case("run:b", 2)
    baseline = ComparisonInput(baseline.run, baseline.environment, baseline.machine, AnalysisReport("run:a"))
    target = ComparisonInput(target.run, target.environment, target.machine, AnalysisReport("run:b"))

    result = DeterministicComparisonEngine().compare(baseline, target)

    assert not result.compatible
    assert result.metrics == ()
    assert "METRICS_MISSING" in {item.code for item in result.warnings}


def test_environment_ids_may_differ_but_attributes_must_match() -> None:
    baseline = _case("run:a", 1)
    same_values_different_id = Environment(
        "env:2",
        "game",
        application_version="1",
        graphics_api="DX12",
        resolution="1920x1080",
        settings={"quality": "high"},
    )
    result = DeterministicComparisonEngine().compare(
        baseline,
        _case("run:b", 2, env=same_values_different_id),
    )
    assert result.compatible
    assert "ENVIRONMENT_ID_DIFFERENT" in {item.code for item in result.warnings}

    different_attributes = Environment(
        "env:3",
        "game",
        application_version="1",
        graphics_api="DX12",
        resolution="1920x1080",
        settings={"quality": "high"},
        attributes={"hdr": "on"},
    )
    result = DeterministicComparisonEngine().compare(
        baseline,
        _case("run:c", 2, env=different_attributes),
    )
    assert not result.compatible
    assert "ENVIRONMENT_MISMATCH" in {item.code for item in result.warnings}


def test_machine_attributes_are_part_of_compatibility() -> None:
    baseline = _case("run:a", 1)
    changed = Machine("machine:1", "windows", "cpu", "gpu", 16, "Windows", "11", "driver", {"bios": "2"})
    result = DeterministicComparisonEngine().compare(
        baseline,
        _case("run:b", 2, machine=changed),
    )
    assert not result.compatible
    assert "MACHINE_MISMATCH" in {item.code for item in result.warnings}

    different_id_and_attributes = Machine(
        "machine:2", "windows", "cpu", "gpu", 16, "Windows", "11", "driver", {"bios": "2"}
    )
    result = DeterministicComparisonEngine().compare(
        baseline,
        _case("run:c", 2, machine=different_id_and_attributes),
    )
    assert {item.code for item in result.warnings} >= {"MACHINE_ID_MISMATCH", "MACHINE_MISMATCH"}


def _env_with(**attributes: str) -> Environment:
    return Environment(
        "env:1", "game", application_version="1", graphics_api="DX12",
        resolution="1920x1080", settings={"quality": "high"}, attributes=attributes,
    )


def test_display_name_difference_does_not_block_comparison() -> None:
    left = _case("run:a", 100, env=_env_with(display_name="Game X"))
    right_env = _env_with(display_name="Game Y")
    right = _case("run:b", 120, env=right_env)
    # Sanity: without the volatile-key exclusion this would mismatch.
    assert left.environment.attributes["display_name"] != right.environment.attributes["display_name"]

    result = DeterministicComparisonEngine().compare(left, right)

    assert result.compatible is True
    assert all(item.code != "ENVIRONMENT_MISMATCH" for item in result.warnings)


def test_frame_generation_mismatch_warns_without_blocking() -> None:
    result = DeterministicComparisonEngine().compare(
        _case("run:a", 160, env=_env_with(frame_generation="on")),
        _case("run:b", 66, env=_env_with(frame_generation="off")),
    )
    assert result.compatible is True
    assert "FRAME_GENERATION_MISMATCH" in {item.code for item in result.warnings}


def test_frame_generation_recorded_one_side_warns() -> None:
    result = DeterministicComparisonEngine().compare(
        _case("run:a", 160, env=_env_with(frame_generation="on")),
        _case("run:b", 66),
    )
    assert result.compatible is True
    assert "FRAME_GENERATION_UNKNOWN" in {item.code for item in result.warnings}


def test_deterministic_engine_and_csv_import_runs_are_compatible(tmp_path: Path) -> None:
    from perflens.analysis_engine import DeterministicAnalysisEngine
    from perflens.csv_import import import_csv_run
    from perflens.normalizer import PresentMonNormalizer

    csv_a = tmp_path / "before.csv"
    csv_b = tmp_path / "after.csv"
    header = "Application,ProcessID,TimeInSeconds,MsBetweenPresents\n"
    rows_a = "\n".join(f"game.exe,100,{i * 0.016:.5f},16.0" for i in range(10))
    rows_b = "\n".join(f"game.exe,101,{i * 0.012:.5f},12.0" for i in range(10))
    csv_a.write_text(header + rows_a + "\n", encoding="utf-8")
    csv_b.write_text(header + rows_b + "\n", encoding="utf-8")

    store_dir = tmp_path / "store"
    from perflens.artifact_store import FilesystemArtifactStore

    store = FilesystemArtifactStore(store_dir)
    res_a = import_csv_run(store, csv_a, application_name="game.exe")
    res_b = import_csv_run(store, csv_b, application_name="game.exe")

    man_a = store.read_manifest(res_a.run.run_id)
    man_b = store.read_manifest(res_b.run.run_id)
    ds_a = PresentMonNormalizer().normalize(man_a.run, man_a.artifacts, store)
    ds_b = PresentMonNormalizer().normalize(man_b.run, man_b.artifacts, store)
    assert man_a.environment is not None and man_b.environment is not None
    rep_a = DeterministicAnalysisEngine().analyze(man_a.run, ds_a, man_a.environment)
    rep_b = DeterministicAnalysisEngine().analyze(man_b.run, ds_b, man_b.environment)

    result = DeterministicComparisonEngine().compare(
        ComparisonInput(man_a.run, man_a.environment, man_a.machine, rep_a),
        ComparisonInput(man_b.run, man_b.environment, man_b.machine, rep_b),
    )

    assert result.compatible is True
    assert all(w.code != "ENVIRONMENT_MISMATCH" for w in result.warnings)
    assert all(not w.blocking for w in result.warnings if w.code == "METRIC_VALUE_MISSING")
