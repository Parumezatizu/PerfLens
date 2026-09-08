from datetime import datetime, timezone

import pytest

from perflens import (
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
from perflens.domain_compat import metric_from_value, sample_from_frame
from perflens.models import FrameSample


def test_domain_contracts_are_source_neutral_and_composable() -> None:
    run = Run(
        "run-1",
        state="analyzed",
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ended_at=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        environment_id="env:apex",
        machine_id="machine:local",
        collector_id="presentmon-cli",
        artifact_ids=("artifact:csv",),
    )
    machine = Machine("machine:local", "windows", gpu_model="GPU")
    environment = Environment("env:apex", "r5apex", graphics_api="DX12")
    artifact = Artifact("artifact:csv", run.run_id, "raw_capture", "presentmon", "capture.csv", "text/csv")
    sample = Sample("sample-1", run.run_id, 1_000, values={"frame_time": 16.0}, units={"frame_time": "ms"}, source_artifact_id=artifact.artifact_id)
    event = Event("event-1", run.run_id, "stutter_candidate", 1_000, derived=True)
    metric = DerivedMetric("metric-1", run.run_id, "average_fps", 62.5, "fps", "run", "analysis-v1", evidence_event_ids=(event.event_id,))
    dataset = NormalizedDataset(run.run_id, samples=(sample,), events=(event,), source_artifact_ids=(artifact.artifact_id,))
    report = AnalysisReport(run.run_id, derived_metrics=(metric,), events=(event,))

    assert machine.gpu_model == "GPU"
    assert environment.application_name == "r5apex"
    assert dataset.samples[0].values["frame_time"] == 16.0
    assert report.derived_metrics[0].unit == "fps"


def test_legacy_frame_maps_to_canonical_sample() -> None:
    legacy = FrameSample(3, 16.0, 0.25, cpu_busy_percent=40.0, gpu_busy_ms=12.0)
    sample = sample_from_frame("run-1", legacy, source_artifact_id="artifact:csv")
    assert sample.timestamp_ns == 250_000_000
    assert sample.duration_ns == 16_000_000
    assert sample.values == {"frame_time": 16.0, "cpu_busy": 40.0, "gpu_busy_time": 12.0}
    assert sample.units["cpu_busy"] == "%"


def test_legacy_summary_maps_to_derived_metric() -> None:
    metric = metric_from_value("run-1", "p95_frame_time", 33.0, "ms")
    assert metric.metric_id == "run-1:p95_frame_time"
    assert metric.definition_version == "legacy-v0"


@pytest.mark.parametrize("factory", [
    lambda: Machine("machine", None),
    lambda: Environment("env", None),
    lambda: Artifact("a", "r", "raw_capture", None, "x", "text/plain"),
    lambda: Event("e", "r", None, 0),
    lambda: DerivedMetric("m", "r", None, 1.0, "ms", "run", "v1"),
    lambda: Sample("s", "r", 0, values={"x": float("nan")}, units={"x": "ms"}),
    lambda: Artifact("a", "r", "raw_capture", "x", "x", "text/plain", sha256="bad"),
    lambda: Run("r", started_at=datetime(2026, 1, 1), ended_at=datetime(2026, 1, 1)),
])
def test_domain_contracts_reject_unsafe_or_ambiguous_values(factory) -> None:
    with pytest.raises((TypeError, ValueError)):
        factory()
