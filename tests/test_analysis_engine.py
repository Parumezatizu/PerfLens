from datetime import datetime, timezone

import pytest

from perflens.analysis_engine import DeterministicAnalysisEngine
from perflens.domain import Environment, Event, NormalizedDataset, Run, Sample
from perflens.metrics import ANALYSIS_DEFINITION_VERSION, METRIC_DEFINITIONS, MetricDefinition


def _run() -> tuple[Run, Environment]:
    environment = Environment("env:test", "game")
    return Run("run:test", environment_id=environment.environment_id), environment


def _dataset(run_id: str, *, telemetry: bool = True, source: tuple[str, ...] = ("artifact:raw",)) -> NormalizedDataset:
    values = [{"frame_time": 16.0}, {"frame_time": 16.0}, {"frame_time": 40.0}]
    if telemetry:
        for item in values:
            item.update({"cpu_busy": 50.0, "gpu_busy": 40.0, "cpu_busy_time": 5.0, "gpu_busy_time": 8.0, "gpu_wait": 1.0})
    return NormalizedDataset(
        run_id,
        samples=tuple(
            Sample(f"sample:{index}", run_id, index * 16_000_000, values=item, units={
                key: ("%" if key in {"cpu_busy", "gpu_busy"} else "ms") for key in item
            })
            for index, item in enumerate(values)
        ),
        source_artifact_ids=source,
    )


def test_analysis_engine_returns_stable_versioned_metrics_and_evidence() -> None:
    run, environment = _run()
    report = DeterministicAnalysisEngine().analyze(run, _dataset(run.run_id), environment)

    assert report.definition_version == ANALYSIS_DEFINITION_VERSION
    assert report.engine_version == "perflens-analysis-engine-v1"
    assert [metric.key for metric in report.derived_metrics] == list(METRIC_DEFINITIONS)
    assert all(metric.evidence_artifact_ids == ("artifact:raw",) for metric in report.derived_metrics)
    assert report.events[0].attributes["frame_index"] == "2"
    threshold = next(metric for metric in report.derived_metrics if metric.key == "stutter_threshold_ms")
    assert threshold.evidence_event_ids == (report.events[0].event_id,)
    assert set(report.events[0].attributes) == {"frame_index", "time_seconds", "frame_time_ms", "threshold_ms"}


def test_missing_telemetry_keeps_optional_metrics_as_none() -> None:
    run, environment = _run()
    report = DeterministicAnalysisEngine().analyze(run, _dataset(run.run_id, telemetry=False), environment)
    metrics = {metric.key: metric for metric in report.derived_metrics}

    assert metrics["cpu_busy_average_percent"].value is None
    assert metrics["gpu_busy_average_ms"].value is None
    assert "missing telemetry: cpu_busy" in report.limitations


def test_empty_dataset_and_alignment_are_rejected() -> None:
    run, environment = _run()
    with pytest.raises(ValueError, match="空"):
        DeterministicAnalysisEngine().analyze(run, NormalizedDataset(run.run_id), environment)
    with pytest.raises(ValueError, match="一致"):
        DeterministicAnalysisEngine().analyze(run, _dataset("other"), environment)


def test_invalid_metric_and_unit_are_rejected() -> None:
    run, environment = _run()
    bad_metric = Sample("sample:bad", run.run_id, 0, values={"frame_time": 16.0, "watts": 1.0}, units={"frame_time": "ms", "watts": "W"})
    with pytest.raises(ValueError, match="未知"):
        DeterministicAnalysisEngine().analyze(run, NormalizedDataset(run.run_id, samples=(bad_metric,)), environment)
    bad_unit = Sample("sample:bad-unit", run.run_id, 0, values={"frame_time": 16.0}, units={"frame_time": "seconds"})
    with pytest.raises(ValueError, match="unit"):
        DeterministicAnalysisEngine().analyze(run, NormalizedDataset(run.run_id, samples=(bad_unit,)), environment)


def test_values_match_existing_pipeline() -> None:
    run, environment = _run()
    report = DeterministicAnalysisEngine().analyze(run, _dataset(run.run_id), environment)
    values = {metric.key: metric.value for metric in report.derived_metrics}

    assert values["average_fps"] == pytest.approx(1000 / ((16 + 16 + 40) / 3))
    assert values["frame_time_p50_ms"] == 16.0
    assert values["frame_time_p95_ms"] == pytest.approx(37.6)
    assert values["frame_count"] == 3


def test_metric_definition_is_immutable() -> None:
    definition = MetricDefinition("x", "ms", "run", "test")
    with pytest.raises(AttributeError):
        definition.key = "changed"  # type: ignore[misc]
    with pytest.raises(TypeError):
        METRIC_DEFINITIONS["new"] = definition  # type: ignore[index]


def test_unknown_normalized_quality_is_not_reported_as_zero_and_long_ids_are_safe() -> None:
    environment = Environment("env:long", "game")
    run_id = "r" * 128
    run = Run(run_id, environment_id=environment.environment_id)
    dataset = _dataset(run_id, telemetry=False, source=())

    report = DeterministicAnalysisEngine().analyze(run, dataset, environment)

    metrics = {metric.key: metric for metric in report.derived_metrics}
    assert metrics["skipped_row_count"].value is None
    assert any("skipped_row_count is unavailable" in item for item in report.limitations)
    assert all(len(metric.metric_id) <= 128 for metric in report.derived_metrics)
    assert all(len(event.event_id) <= 128 for event in report.events)


def test_normalized_events_are_preserved_without_false_metric_attribution() -> None:
    run, environment = _run()
    source_event = Event("event:mode", run.run_id, "display_mode", 0)
    dataset = _dataset(run.run_id)
    dataset = NormalizedDataset(
        dataset.run_id,
        samples=dataset.samples,
        events=(source_event,),
        source_artifact_ids=dataset.source_artifact_ids,
    )

    report = DeterministicAnalysisEngine().analyze(run, dataset, environment)

    assert report.events[0] == source_event
    assert any("not automatically attributed" in item for item in report.limitations)


def test_normalized_event_id_collisions_are_rejected() -> None:
    run, environment = _run()
    dataset = _dataset(run.run_id)
    duplicate = Event("event:duplicate", run.run_id, "mode", 0)
    invalid = NormalizedDataset(
        dataset.run_id,
        samples=dataset.samples,
        events=(duplicate, duplicate),
        source_artifact_ids=dataset.source_artifact_ids,
    )

    with pytest.raises(ValueError, match="重複"):
        DeterministicAnalysisEngine().analyze(run, invalid, environment)
