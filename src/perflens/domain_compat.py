"""Compatibility mappings from the v0.2 models to platform concepts."""

from __future__ import annotations

from datetime import datetime

from .collector import CaptureArtifact
from .domain import Artifact, DerivedMetric, Run, Sample
from .models import FrameSample
from .processes import ProcessIdentity


def run_from_process(
    run_id: str,
    identity: ProcessIdentity,
    *,
    state: str = "planned",
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
) -> Run:
    """Represent the current process/session identity as a platform Run."""

    return Run(
        run_id=run_id,
        state=state,  # type: ignore[arg-type]
        started_at=started_at,
        ended_at=ended_at,
        environment_id=f"app:{identity.name}",
        collector_id="presentmon-cli",
    )


def artifact_from_capture(run_id: str, artifact: CaptureArtifact, *, sha256: str | None = None) -> Artifact:
    """Map a completed v0 capture artifact without copying or rewriting it."""

    return Artifact(
        artifact_id=f"capture:{run_id}",
        run_id=run_id,
        role="raw_capture",
        source="presentmon",
        uri=str(artifact.output_path),
        content_type="text/csv",
        sha256=sha256,
        producer="PresentMon CLI",
    )


def sample_from_frame(
    run_id: str,
    sample: FrameSample,
    *,
    source_artifact_id: str | None = None,
    quality_flags: tuple[str, ...] = (),
) -> Sample:
    """Map one normalized legacy frame to canonical metric IDs and units."""

    values: dict[str, int | float] = {"frame_time": sample.frame_time_ms}
    units = {"frame_time": "ms"}
    optional = (
        ("cpu_busy", sample.cpu_busy_percent, "%"),
        ("gpu_busy", sample.gpu_busy_percent, "%"),
        ("cpu_busy_time", sample.cpu_busy_ms, "ms"),
        ("gpu_busy_time", sample.gpu_busy_ms, "ms"),
        ("gpu_wait", sample.gpu_wait_ms, "ms"),
    )
    for key, value, unit in optional:
        if value is not None:
            values[key] = value
            units[key] = unit
    return Sample(
        sample_id=f"frame:{sample.frame_index}",
        run_id=run_id,
        timestamp_ns=round(sample.time_seconds * 1_000_000_000),
        duration_ns=round(sample.frame_time_ms * 1_000_000),
        values=values,
        units=units,
        source_artifact_id=source_artifact_id,
        quality_flags=quality_flags,
    )


def metric_from_value(
    run_id: str,
    key: str,
    value: int | float | None,
    unit: str,
    *,
    definition_version: str = "legacy-v0",
) -> DerivedMetric:
    """Wrap one existing summary value as a versioned derived metric."""

    return DerivedMetric(
        metric_id=f"{run_id}:{key}",
        run_id=run_id,
        key=key,
        value=value,
        unit=unit,
        scope="run",
        definition_version=definition_version,
    )


__all__ = ["artifact_from_capture", "metric_from_value", "run_from_process", "sample_from_frame"]
