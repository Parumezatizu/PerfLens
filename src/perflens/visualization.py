"""Pure, source-neutral read models for the PerfLens visualisation layer."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from .artifact_store import RunManifest
from .comparison import ComparisonResult, ComparisonWarning, MetricComparison
from .processes import combine_display_label
from .domain import (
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


class VisualizationError(RuntimeError):
    """Raised when visualization inputs are inconsistent or unsafe to display."""


@dataclass(frozen=True, slots=True)
class SessionBrowserItem:
    run_id: str
    state: str
    application_name: str
    application_version: str | None
    started_at: datetime | None
    ended_at: datetime | None
    machine_id: str | None
    environment_id: str | None
    artifact_count: int
    has_raw_capture: bool
    has_analysis: bool


@dataclass(frozen=True, slots=True)
class FrameTimePoint:
    sample_index: int
    timestamp_ns: int
    frame_time_ms: float
    quality_flags: tuple[str, ...]
    stutter_candidate: bool


@dataclass(frozen=True, slots=True)
class FrameTimeView:
    run_id: str
    points: tuple[FrameTimePoint, ...]
    total_samples: int
    downsampled: bool
    frame_time_p50_ms: float | None
    frame_time_p95_ms: float | None
    frame_time_p99_ms: float | None


@dataclass(frozen=True, slots=True)
class ComparisonView:
    """Validated presentation data for one deterministic Run comparison."""

    baseline_run_id: str
    target_run_id: str
    compatible: bool
    metrics: tuple[MetricComparison, ...]
    warnings: tuple[ComparisonWarning, ...]


def _validate_manifest(manifest: RunManifest) -> None:
    if not isinstance(manifest, RunManifest) or not isinstance(manifest.run, Run):
        raise VisualizationError("manifestの型が不正です")
    if manifest.schema_version not in {"1", "2"}:
        raise VisualizationError("manifestのschema_versionが不正です")
    run = manifest.run
    artifacts = manifest.artifacts
    if not isinstance(artifacts, tuple) or not all(isinstance(a, Artifact) for a in artifacts):
        raise VisualizationError("manifest.artifactsの型が不正です")
    ids = tuple(a.artifact_id for a in artifacts)
    if len(ids) != len(set(ids)) or len(ids) != len(run.artifact_ids) or set(ids) != set(run.artifact_ids):
        raise VisualizationError("manifest.runとartifactsの整合性が不正です")
    if any(a.run_id != run.run_id for a in artifacts):
        raise VisualizationError("artifactのrun_idが不一致です")
    if manifest.environment is not None:
        if not isinstance(manifest.environment, Environment):
            raise VisualizationError("environment snapshotの型が不正です")
        if manifest.environment.environment_id != run.environment_id:
            raise VisualizationError("environment snapshotが不一致です")
    if manifest.machine is not None:
        if not isinstance(manifest.machine, Machine):
            raise VisualizationError("machine snapshotの型が不正です")
        if manifest.machine.machine_id != run.machine_id:
            raise VisualizationError("machine snapshotが不一致です")


def build_session_browser(manifests: Iterable[RunManifest]) -> tuple[SessionBrowserItem, ...]:
    items: list[SessionBrowserItem] = []
    seen: set[str] = set()
    for manifest in manifests:
        _validate_manifest(manifest)
        run = manifest.run
        if run.run_id in seen:
            raise VisualizationError("manifestのrun_idが重複しています")
        seen.add(run.run_id)
        env = manifest.environment
        if env is None:
            application_label = "Unknown"
        else:
            # Keep both names searchable: the friendly product label first,
            # the executable name in parentheses for traceability.
            application_label = combine_display_label(
                env.application_name, env.attributes.get("display_name")
            )
        items.append(SessionBrowserItem(
            run.run_id, run.state,
            application_label,
            env.application_version if env else None,
            run.started_at, run.ended_at, run.machine_id, run.environment_id,
            len(manifest.artifacts),
            any(a.role == "raw_capture" for a in manifest.artifacts),
            any(a.role == "analysis" for a in manifest.artifacts),
        ))
    return tuple(sorted(items, key=lambda item: (
        -(item.started_at.timestamp() if item.started_at is not None else float("-inf")),
        item.run_id,
    )))


def filter_session_browser(
    items: Iterable[SessionBrowserItem],
    *,
    application_query: str = "",
    state: str | None = None,
    started_after: datetime | None = None,
    started_before: datetime | None = None,
) -> tuple[SessionBrowserItem, ...]:
    """Filter manifest projections without opening Raw artifacts."""

    if not isinstance(application_query, str):
        raise VisualizationError("application_queryは文字列である必要があります")
    if state is not None and (not isinstance(state, str) or not state):
        raise VisualizationError("stateは空でない文字列またはNoneである必要があります")
    for name, value in (("started_after", started_after), ("started_before", started_before)):
        if value is not None and (
            not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None
        ):
            raise VisualizationError(f"{name}はtimezone付きdatetimeまたはNoneである必要があります")
    if started_after is not None and started_before is not None and started_after > started_before:
        raise VisualizationError("started_afterはstarted_before以前である必要があります")

    normalized_query = application_query.strip().casefold()
    selected: list[SessionBrowserItem] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, SessionBrowserItem):
            raise VisualizationError("session browser itemの型が不正です")
        if not item.run_id or item.run_id in seen:
            raise VisualizationError("session browser itemのRun IDが不正または重複しています")
        seen.add(item.run_id)
        if normalized_query and normalized_query not in item.application_name.casefold():
            continue
        if state is not None and item.state != state:
            continue
        if started_after is not None or started_before is not None:
            if item.started_at is None:
                continue
            if started_after is not None and item.started_at < started_after:
                continue
            if started_before is not None and item.started_at > started_before:
                continue
        selected.append(item)
    return tuple(sorted(selected, key=lambda item: (
        -(item.started_at.timestamp() if item.started_at is not None else float("-inf")),
        item.run_id,
    )))


def _metric_value(report: AnalysisReport, key: str) -> float | None:
    matches = [m for m in report.derived_metrics if m.key == key]
    if len(matches) > 1:
        raise VisualizationError(f"reportにmetric {key}が重複しています")
    if not matches:
        return None
    metric = matches[0]
    if not isinstance(metric, DerivedMetric) or metric.unit != "ms" or metric.scope != "run":
        raise VisualizationError(f"metric {key}の定義がframe-time viewと一致しません")
    value = metric.value
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)) else None


def build_frame_time_view(manifest: RunManifest, dataset: NormalizedDataset, report: AnalysisReport, max_points: int = 1200) -> FrameTimeView:
    if not isinstance(max_points, int) or isinstance(max_points, bool) or max_points < 1:
        raise VisualizationError("max_pointsは1以上の整数である必要があります")
    _validate_manifest(manifest)
    if not isinstance(dataset, NormalizedDataset) or not isinstance(report, AnalysisReport):
        raise VisualizationError("dataset/reportの型が不正です")
    run_id = manifest.run.run_id
    if dataset.run_id != run_id or report.run_id != run_id:
        raise VisualizationError("run_idのprovenanceが不一致です")
    artifact_ids = {a.artifact_id for a in manifest.artifacts}
    if (
        not dataset.source_artifact_ids
        or len(dataset.source_artifact_ids) != len(set(dataset.source_artifact_ids))
        or not set(dataset.source_artifact_ids).issubset(artifact_ids)
    ):
        raise VisualizationError("datasetがmanifest外のArtifactを参照しています")
    if not all(isinstance(item, Sample) for item in dataset.samples) or not all(
        isinstance(item, Event) for item in dataset.events
    ):
        raise VisualizationError("dataset内の観測型が不正です")
    sample_ids = tuple(item.sample_id for item in dataset.samples)
    if len(sample_ids) != len(set(sample_ids)):
        raise VisualizationError("datasetのsample_idが重複しています")
    dataset_event_ids = tuple(item.event_id for item in dataset.events)
    if len(dataset_event_ids) != len(set(dataset_event_ids)):
        raise VisualizationError("datasetのevent_idが重複しています")
    if any(
        item.run_id != run_id
        or (item.source_artifact_id is not None and item.source_artifact_id not in artifact_ids)
        for item in (*dataset.samples, *dataset.events)
    ):
        raise VisualizationError("dataset内のprovenanceが不正です")
    report_event_ids: set[str] = set()
    for event in report.events:
        if not isinstance(event, Event) or event.run_id != run_id:
            raise VisualizationError("report eventのprovenanceが不正です")
        if event.event_id in report_event_ids:
            raise VisualizationError("report event_idが重複しています")
        report_event_ids.add(event.event_id)
        if event.source_artifact_id is not None and event.source_artifact_id not in artifact_ids:
            raise VisualizationError("report eventがmanifest外のArtifactを参照しています")
    if not all(isinstance(metric, DerivedMetric) for metric in report.derived_metrics):
        raise VisualizationError("report metricの型が不正です")
    metric_ids = tuple(metric.metric_id for metric in report.derived_metrics)
    metric_keys = tuple(metric.key for metric in report.derived_metrics)
    if len(metric_ids) != len(set(metric_ids)):
        raise VisualizationError("reportのmetric_idが重複しています")
    if len(metric_keys) != len(set(metric_keys)):
        raise VisualizationError("reportのmetric keyが重複しています")
    for metric in report.derived_metrics:
        if not isinstance(metric, DerivedMetric) or metric.run_id != run_id:
            raise VisualizationError("report metricのprovenanceが不正です")
        if not set(metric.evidence_artifact_ids).issubset(artifact_ids):
            raise VisualizationError("reportがmanifest外のArtifactを参照しています")
        if len(metric.evidence_artifact_ids) != len(set(metric.evidence_artifact_ids)):
            raise VisualizationError("reportのevidence Artifact参照が重複しています")
        if len(metric.evidence_event_ids) != len(set(metric.evidence_event_ids)):
            raise VisualizationError("reportのevidence Event参照が重複しています")
        if not set(metric.evidence_event_ids).issubset(report_event_ids):
            raise VisualizationError("reportが存在しないEventを参照しています")
    if not dataset.samples:
        raise VisualizationError("dataset.samplesが空です")
    flags: dict[int, bool] = {}
    for event in report.events:
        if event.kind != "stutter_candidate":
            continue
        raw = event.attributes.get("frame_index")
        if raw is None or not isinstance(raw, str) or (
            not raw.isdecimal() or (len(raw) > 1 and raw.startswith("0"))
        ):
            raise VisualizationError("stutter eventのframe_indexが不正です")
        index = int(raw)
        if index < 0 or index >= len(dataset.samples):
            raise VisualizationError("stutter eventのframe_indexが範囲外です")
        flags[index] = True
    total = len(dataset.samples)
    for sample in dataset.samples:
        value = sample.values.get("frame_time")
        if sample.units.get("frame_time") != "ms" or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
            raise VisualizationError("frame_timeは有限の正のms値である必要があります")
        quality_flags = tuple(sample.quality_flags)
        if any(not isinstance(flag, str) or not flag for flag in quality_flags):
            raise VisualizationError("sampleのquality_flagsが不正です")
    downsampled = total > max_points
    if downsampled and max_points <= 1:
        selected = [0]
    elif downsampled:
        indices = {0, total - 1}
        strongest_stutters = sorted(
            flags,
            key=lambda index: (-float(dataset.samples[index].values["frame_time"]), index),
        )
        for index in strongest_stutters:
            if len(indices) >= max_points:
                break
            indices.add(index)

        # Fill remaining slots from a regular grid after reserving the
        # endpoints and strongest stutter candidates.
        grid = tuple((i * (total - 1)) // (max_points - 1) for i in range(max_points))
        available = [index for index in grid if index not in indices]
        remaining = max_points - len(indices)
        if remaining:
            available_count = len(available)
            indices.update(
                available[((2 * slot + 1) * available_count) // (2 * remaining)]
                for slot in range(remaining)
            )
        selected = sorted(indices)
    else:
        selected = range(total)
    points: list[FrameTimePoint] = []
    for index in selected:
        sample = dataset.samples[index]
        points.append(
            FrameTimePoint(
                index,
                sample.timestamp_ns,
                float(sample.values["frame_time"]),
                tuple(sample.quality_flags),
                flags.get(index, False),
            )
        )
    metrics = (
        _metric_value(report, "frame_time_p50_ms"),
        _metric_value(report, "frame_time_p95_ms"),
        _metric_value(report, "frame_time_p99_ms"),
    )
    if any(value is not None and value < 0 for value in metrics):
        raise VisualizationError("frame-time percentileは0以上である必要があります")
    return FrameTimeView(run_id, tuple(points), total, downsampled, *metrics)


def build_comparison_view(result: ComparisonResult) -> ComparisonView:
    """Validate the source-neutral comparison before a renderer consumes it."""

    if not isinstance(result, ComparisonResult):
        raise VisualizationError("comparison resultの型が不正です")
    if not result.baseline_run_id or not result.target_run_id:
        raise VisualizationError("comparison resultのRun IDが空です")
    if result.baseline_run_id == result.target_run_id:
        raise VisualizationError("comparison resultのRun IDが重複しています")
    if not isinstance(result.compatible, bool):
        raise VisualizationError("comparison resultのcompatibleが不正です")
    if not isinstance(result.metrics, tuple) or not all(isinstance(item, MetricComparison) for item in result.metrics):
        raise VisualizationError("comparison resultのmetricsが不正です")
    metric_keys = tuple(item.key for item in result.metrics)
    if len(metric_keys) != len(set(metric_keys)):
        raise VisualizationError("comparison resultのmetric keyが重複しています")
    for metric in result.metrics:
        for name, value in (
            ("key", metric.key),
            ("unit", metric.unit),
            ("scope", metric.scope),
            ("definition_version", metric.definition_version),
        ):
            if not isinstance(value, str) or not value:
                raise VisualizationError(f"comparison metricの{name}が不正です")
        for name, value in (
            ("baseline_value", metric.baseline_value),
            ("target_value", metric.target_value),
            ("delta", metric.delta),
            ("relative_delta", metric.relative_delta),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value))
            ):
                raise VisualizationError(f"comparison metricの{name}が不正です")
        for name, values in (
            ("baseline_evidence_artifact_ids", metric.baseline_evidence_artifact_ids),
            ("target_evidence_artifact_ids", metric.target_evidence_artifact_ids),
            ("baseline_evidence_event_ids", metric.baseline_evidence_event_ids),
            ("target_evidence_event_ids", metric.target_evidence_event_ids),
        ):
            if not isinstance(values, tuple) or any(not isinstance(item, str) or not item for item in values):
                raise VisualizationError(f"comparison metricの{name}が不正です")
    if not isinstance(result.warnings, tuple) or not all(
        isinstance(item, ComparisonWarning) for item in result.warnings
    ):
        raise VisualizationError("comparison resultのwarningsが不正です")
    if any(
        not isinstance(item.code, str) or not item.code
        or not isinstance(item.message, str) or not item.message
        or not isinstance(item.blocking, bool)
        for item in result.warnings
    ):
        raise VisualizationError("comparison resultのwarning内容が不正です")
    if result.compatible == any(item.blocking for item in result.warnings):
        raise VisualizationError("comparison resultのcompatibleとwarningが不整合です")
    return ComparisonView(
        result.baseline_run_id,
        result.target_run_id,
        result.compatible,
        result.metrics,
        result.warnings,
    )


__all__ = [
    "VisualizationError",
    "SessionBrowserItem",
    "FrameTimePoint",
    "FrameTimeView",
    "ComparisonView",
    "build_session_browser",
    "filter_session_browser",
    "build_frame_time_view",
    "build_comparison_view",
]
