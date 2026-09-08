"""Versioned, source-neutral definitions for deterministic analysis metrics."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


ANALYSIS_DEFINITION_VERSION = "perflens-analysis-v1"


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    """The stable meaning of one derived metric."""

    key: str
    unit: str
    scope: str
    description: str
    definition_version: str = ANALYSIS_DEFINITION_VERSION

    def __post_init__(self) -> None:
        for name, value in (
            ("key", self.key),
            ("unit", self.unit),
            ("scope", self.scope),
            ("description", self.description),
            ("definition_version", self.definition_version),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")


_DEFINITIONS = (
    MetricDefinition("average_fps", "fps", "run", "Average frames per second derived from mean frame time."),
    MetricDefinition("frame_time_p50_ms", "ms", "run", "50th percentile accepted frame time."),
    MetricDefinition("frame_time_p95_ms", "ms", "run", "95th percentile accepted frame time."),
    MetricDefinition("frame_time_p99_ms", "ms", "run", "99th percentile accepted frame time."),
    MetricDefinition("one_percent_low_fps", "fps", "run", "FPS computed from the slowest one percent of accepted frames."),
    MetricDefinition("zero_one_percent_low_fps", "fps", "run", "FPS computed from the slowest 0.1 percent of accepted frames."),
    MetricDefinition("cpu_busy_average_percent", "%", "run", "Mean canonical CPU busy percentage when available."),
    MetricDefinition("gpu_busy_average_percent", "%", "run", "Mean canonical GPU busy percentage when available."),
    MetricDefinition("cpu_busy_average_ms", "ms", "run", "Mean canonical CPU busy duration when available."),
    MetricDefinition("gpu_busy_average_ms", "ms", "run", "Mean canonical GPU busy duration when available."),
    MetricDefinition("gpu_wait_average_ms", "ms", "run", "Mean canonical GPU wait duration when available."),
    MetricDefinition("frame_count", "count", "run", "Number of accepted frame samples."),
    MetricDefinition("skipped_row_count", "count", "run", "Number of rows skipped before normalization."),
    MetricDefinition("stutter_threshold_ms", "ms", "run", "Frame-time threshold used to identify stutter candidates."),
)

METRIC_DEFINITIONS: Mapping[str, MetricDefinition] = MappingProxyType(
    {definition.key: definition for definition in _DEFINITIONS}
)


def get_metric_definition(key: str) -> MetricDefinition:
    """Return a registered definition or raise a clear error."""

    try:
        return METRIC_DEFINITIONS[key]
    except KeyError as exc:
        raise ValueError(f"未知のmetric keyです: {key}") from exc


__all__ = [
    "ANALYSIS_DEFINITION_VERSION",
    "METRIC_DEFINITIONS",
    "MetricDefinition",
    "get_metric_definition",
]
