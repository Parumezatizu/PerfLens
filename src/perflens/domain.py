"""Source-neutral platform concepts for the incremental PerfLens migration.

These models deliberately do not import PresentMon, CSV, Tkinter, or Windows
types. Existing v0 models remain public compatibility views until adapters can
map them to these concepts.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Mapping


RunState = Literal["planned", "collecting", "collected", "normalized", "analyzed", "failed"]
ArtifactRole = Literal[
    "raw_capture",
    "status",
    "collector_log",
    "manifest",
    "normalized",
    "analysis",
    "prompt",
    "other",
]
Confidence = Literal["high", "medium", "low", "unknown"]

_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def _required_id(name: str, value: str) -> None:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise ValueError(f"{name}は1..128文字の安全なIDである必要があります")


def _optional_text(name: str, value: str | None, limit: int = 512) -> None:
    if value is not None:
        _required_text(name, value, limit)


def _required_text(name: str, value: str, limit: int = 512) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name}は空でない{limit}文字以内の文字列である必要があります")


def _aware_datetime(name: str, value: datetime | None) -> None:
    if value is not None and (not isinstance(value, datetime) or value.tzinfo is None):
        raise ValueError(f"{name}はタイムゾーン付きdatetimeまたはNoneである必要があります")


def _text_mapping(name: str, value: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name}はMappingである必要があります")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key or not isinstance(item, str):
            raise ValueError(f"{name}は文字列キーと文字列値だけを保持できます")
        result[key] = item
    return result


def _finite_number(name: str, value: int | float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name}は数値である必要があります")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError(f"{name}は有限の数値である必要があります")
    return converted


@dataclass(frozen=True, slots=True)
class Machine:
    """A machine snapshot used for interpreting one or more Runs."""

    machine_id: str
    platform: str
    cpu_model: str | None = None
    gpu_model: str | None = None
    memory_bytes: int | None = None
    os_name: str | None = None
    os_version: str | None = None
    driver_version: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _required_id("machine_id", self.machine_id)
        _required_text("platform", self.platform)
        for name, value in (
            ("cpu_model", self.cpu_model),
            ("gpu_model", self.gpu_model),
            ("os_name", self.os_name),
            ("os_version", self.os_version),
            ("driver_version", self.driver_version),
        ):
            _optional_text(name, value)
        if self.memory_bytes is not None and (
            isinstance(self.memory_bytes, bool)
            or not isinstance(self.memory_bytes, int)
            or self.memory_bytes < 0
        ):
            raise ValueError("memory_bytesは0以上の整数またはNoneである必要があります")
        object.__setattr__(self, "attributes", _text_mapping("attributes", self.attributes))


@dataclass(frozen=True, slots=True)
class Environment:
    """Conditions that can change how a Run should be interpreted."""

    environment_id: str
    application_name: str
    application_version: str | None = None
    graphics_api: str | None = None
    resolution: str | None = None
    settings: Mapping[str, str] = field(default_factory=dict)
    attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _required_id("environment_id", self.environment_id)
        _required_text("application_name", self.application_name)
        for name, value in (
            ("application_version", self.application_version),
            ("graphics_api", self.graphics_api),
            ("resolution", self.resolution),
        ):
            _optional_text(name, value)
        object.__setattr__(self, "settings", _text_mapping("settings", self.settings))
        object.__setattr__(self, "attributes", _text_mapping("attributes", self.attributes))


@dataclass(frozen=True, slots=True)
class Artifact:
    """An immutable source or derived file referenced by a Run."""

    artifact_id: str
    run_id: str
    role: ArtifactRole
    source: str
    uri: str
    content_type: str
    size_bytes: int | None = None
    sha256: str | None = None
    producer: str | None = None
    schema_version: str | None = None

    def __post_init__(self) -> None:
        _required_id("artifact_id", self.artifact_id)
        _required_id("run_id", self.run_id)
        if self.role not in {"raw_capture", "status", "collector_log", "manifest", "normalized", "analysis", "prompt", "other"}:
            raise ValueError("artifact roleが不正です")
        for name, value in (("source", self.source), ("uri", self.uri), ("content_type", self.content_type)):
            _required_text(name, value)
        _optional_text("producer", self.producer)
        _optional_text("schema_version", self.schema_version, limit=128)
        if self.size_bytes is not None and (
            isinstance(self.size_bytes, bool)
            or not isinstance(self.size_bytes, int)
            or self.size_bytes < 0
        ):
            raise ValueError("size_bytesは0以上の整数またはNoneである必要があります")
        if self.sha256 is not None and not _SHA256_PATTERN.fullmatch(self.sha256):
            raise ValueError("sha256は64桁の16進数またはNoneである必要があります")


@dataclass(frozen=True, slots=True)
class Sample:
    """A source-neutral timestamped observation."""

    sample_id: str
    run_id: str
    timestamp_ns: int
    duration_ns: int | None = None
    values: Mapping[str, int | float] = field(default_factory=dict)
    units: Mapping[str, str] = field(default_factory=dict)
    source_artifact_id: str | None = None
    quality_flags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required_id("sample_id", self.sample_id)
        _required_id("run_id", self.run_id)
        if isinstance(self.timestamp_ns, bool) or not isinstance(self.timestamp_ns, int) or self.timestamp_ns < 0:
            raise ValueError("timestamp_nsは0以上の整数である必要があります")
        if self.duration_ns is not None and (
            isinstance(self.duration_ns, bool)
            or not isinstance(self.duration_ns, int)
            or self.duration_ns < 0
        ):
            raise ValueError("duration_nsは0以上の整数またはNoneである必要があります")
        if not isinstance(self.values, Mapping) or not isinstance(self.units, Mapping):
            raise TypeError("valuesとunitsはMappingである必要があります")
        normalized_values: dict[str, float] = {}
        for key, value in self.values.items():
            if not isinstance(key, str) or not key:
                raise ValueError("metric keyは空でない文字列である必要があります")
            normalized_values[key] = _finite_number(f"values[{key}]", value)
        normalized_units = _text_mapping("units", self.units)
        if set(normalized_values) != set(normalized_units):
            raise ValueError("valuesとunitsのmetric keyは一致する必要があります")
        object.__setattr__(self, "values", normalized_values)
        object.__setattr__(self, "units", normalized_units)
        if self.source_artifact_id is not None:
            _required_id("source_artifact_id", self.source_artifact_id)
        if not isinstance(self.quality_flags, tuple) or any(
            not isinstance(flag, str) or not flag for flag in self.quality_flags
        ):
            raise ValueError("quality_flagsは空でない文字列のtupleである必要があります")


@dataclass(frozen=True, slots=True)
class Event:
    """A point or interval occurrence from a source or derived analysis."""

    event_id: str
    run_id: str
    kind: str
    timestamp_ns: int
    duration_ns: int | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)
    source_artifact_id: str | None = None
    derived: bool = False

    def __post_init__(self) -> None:
        _required_id("event_id", self.event_id)
        _required_id("run_id", self.run_id)
        _required_text("kind", self.kind, limit=128)
        if isinstance(self.timestamp_ns, bool) or not isinstance(self.timestamp_ns, int) or self.timestamp_ns < 0:
            raise ValueError("timestamp_nsは0以上の整数である必要があります")
        if self.duration_ns is not None and (
            isinstance(self.duration_ns, bool)
            or not isinstance(self.duration_ns, int)
            or self.duration_ns < 0
        ):
            raise ValueError("duration_nsは0以上の整数またはNoneである必要があります")
        object.__setattr__(self, "attributes", _text_mapping("attributes", self.attributes))
        if self.source_artifact_id is not None:
            _required_id("source_artifact_id", self.source_artifact_id)
        if not isinstance(self.derived, bool):
            raise TypeError("derivedはboolである必要があります")


@dataclass(frozen=True, slots=True)
class DerivedMetric:
    """A deterministic metric with its definition and evidence provenance."""

    metric_id: str
    run_id: str
    key: str
    value: int | float | None
    unit: str
    scope: str
    definition_version: str
    evidence_artifact_ids: tuple[str, ...] = ()
    evidence_event_ids: tuple[str, ...] = ()
    confidence: Confidence = "unknown"

    def __post_init__(self) -> None:
        _required_id("metric_id", self.metric_id)
        _required_id("run_id", self.run_id)
        for name, value in (("key", self.key), ("unit", self.unit), ("scope", self.scope), ("definition_version", self.definition_version)):
            _required_text(name, value, limit=128)
        if self.value is not None:
            _finite_number("value", self.value)
        if self.confidence not in {"high", "medium", "low", "unknown"}:
            raise ValueError("confidenceが不正です")
        for name, values in (("evidence_artifact_ids", self.evidence_artifact_ids), ("evidence_event_ids", self.evidence_event_ids)):
            if not isinstance(values, tuple) or any(not isinstance(item, str) or not _ID_PATTERN.fullmatch(item) for item in values):
                raise ValueError(f"{name}はIDのtupleである必要があります")


@dataclass(frozen=True, slots=True)
class Run:
    """Aggregate root for one user-controlled measurement."""

    run_id: str
    state: RunState = "planned"
    started_at: datetime | None = None
    ended_at: datetime | None = None
    environment_id: str | None = None
    machine_id: str | None = None
    collector_id: str | None = None
    artifact_ids: tuple[str, ...] = ()
    schema_version: str = "1"

    def __post_init__(self) -> None:
        _required_id("run_id", self.run_id)
        if self.state not in {"planned", "collecting", "collected", "normalized", "analyzed", "failed"}:
            raise ValueError("Run stateが不正です")
        _aware_datetime("started_at", self.started_at)
        _aware_datetime("ended_at", self.ended_at)
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValueError("ended_atはstarted_at以降である必要があります")
        for name, value in (("environment_id", self.environment_id), ("machine_id", self.machine_id), ("collector_id", self.collector_id)):
            if value is not None:
                _required_id(name, value)
        if not isinstance(self.artifact_ids, tuple) or any(
            not isinstance(item, str) or not _ID_PATTERN.fullmatch(item) for item in self.artifact_ids
        ):
            raise ValueError("artifact_idsはIDのtupleである必要があります")
        if len(set(self.artifact_ids)) != len(self.artifact_ids):
            raise ValueError("artifact_idsに重複があります")
        _required_text("schema_version", self.schema_version, limit=128)


@dataclass(frozen=True, slots=True)
class NormalizedDataset:
    """Normalizer output consumed by analysis without source-specific fields.

    Reference IDs are syntax-checked here. Existence and cross-aggregate
    consistency are checked by the application service or catalog, where the
    referenced Artifact records are available.
    """

    run_id: str
    samples: tuple[Sample, ...] = ()
    events: tuple[Event, ...] = ()
    schema_version: str = "1"
    source_artifact_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required_id("run_id", self.run_id)
        _required_text("schema_version", self.schema_version, limit=128)
        if not isinstance(self.samples, tuple) or not all(isinstance(item, Sample) for item in self.samples):
            raise TypeError("samplesはSampleのtupleである必要があります")
        if not isinstance(self.events, tuple) or not all(isinstance(item, Event) for item in self.events):
            raise TypeError("eventsはEventのtupleである必要があります")
        if any(item.run_id != self.run_id for item in (*self.samples, *self.events)):
            raise ValueError("dataset内の観測はrun_idが一致する必要があります")
        if not isinstance(self.source_artifact_ids, tuple) or any(
            not isinstance(item, str) or not _ID_PATTERN.fullmatch(item) for item in self.source_artifact_ids
        ):
            raise ValueError("source_artifact_idsはIDのtupleである必要があります")


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    """Source-neutral deterministic analysis output."""

    run_id: str
    derived_metrics: tuple[DerivedMetric, ...] = ()
    events: tuple[Event, ...] = ()
    engine_version: str = "1"
    definition_version: str = "1"
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required_id("run_id", self.run_id)
        _required_text("engine_version", self.engine_version, limit=128)
        _required_text("definition_version", self.definition_version, limit=128)
        if not isinstance(self.derived_metrics, tuple) or not all(isinstance(item, DerivedMetric) for item in self.derived_metrics):
            raise TypeError("derived_metricsはDerivedMetricのtupleである必要があります")
        if not isinstance(self.events, tuple) or not all(isinstance(item, Event) for item in self.events):
            raise TypeError("eventsはEventのtupleである必要があります")
        if any(item.run_id != self.run_id for item in (*self.derived_metrics, *self.events)):
            raise ValueError("report内の結果はrun_idが一致する必要があります")
        if not isinstance(self.limitations, tuple) or any(not isinstance(item, str) for item in self.limitations):
            raise ValueError("limitationsは文字列のtupleである必要があります")
