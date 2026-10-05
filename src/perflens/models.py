"""Canonical, unit-explicit models shared by ingestion and analysis."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


FrameTimeUnit = Literal["milliseconds", "seconds"]
TimeUnit = Literal["milliseconds", "seconds", "qpc_ticks"]


@dataclass(frozen=True, slots=True)
class DetectedColumns:
    """Source column names selected for each canonical metric."""

    frame_time: str
    frame_time_unit: FrameTimeUnit
    time_seconds: str | None = None
    cpu_busy_percent: str | None = None
    gpu_busy_percent: str | None = None
    gpu_wait_ms: str | None = None
    cpu_busy_ms: str | None = None
    gpu_busy_ms: str | None = None
    process_id: str | None = None
    swap_chain: str | None = None
    time_unit: TimeUnit | None = None
    time_reference: str = "unknown"
    frame_time_semantics: str = "unspecified_frame_interval"

    @property
    def missing_telemetry(self) -> tuple[str, ...]:
        fields = (
            ("cpu_busy", (self.cpu_busy_ms, self.cpu_busy_percent)),
            ("gpu_busy", (self.gpu_busy_ms, self.gpu_busy_percent)),
            ("gpu_wait_ms", (self.gpu_wait_ms,)),
        )
        return tuple(name for name, sources in fields if not any(sources))


@dataclass(frozen=True, slots=True)
class FrameSample:
    """One rendered frame, normalized to milliseconds, seconds, and percent."""

    frame_index: int
    frame_time_ms: float
    time_seconds: float
    cpu_busy_percent: float | None = None
    gpu_busy_percent: float | None = None
    gpu_wait_ms: float | None = None
    cpu_busy_ms: float | None = None
    gpu_busy_ms: float | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.frame_index, int)
            or isinstance(self.frame_index, bool)
            or self.frame_index < 0
        ):
            raise ValueError("frame_indexは0以上の整数である必要があります")
        self._validate_number("frame_time_ms", self.frame_time_ms, positive=True)
        self._validate_number("time_seconds", self.time_seconds)
        for name in ("cpu_busy_ms", "gpu_busy_ms", "gpu_wait_ms"):
            value = getattr(self, name)
            if value is not None:
                self._validate_number(name, value)
        for name in ("cpu_busy_percent", "gpu_busy_percent"):
            value = getattr(self, name)
            if value is not None:
                self._validate_number(name, value, maximum=100.0)

    @staticmethod
    def _validate_number(
        name: str, value: float, *, positive: bool = False, maximum: float | None = None
    ) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name}は有限な数値である必要があります")
        if (positive and value <= 0) or (not positive and value < 0):
            qualifier = "正" if positive else "0以上"
            raise ValueError(f"{name}は{qualifier}の値である必要があります")
        if maximum is not None and value > maximum:
            raise ValueError(f"{name}は0..{maximum:g}の範囲である必要があります")


@dataclass(frozen=True, slots=True)
class QualityIssue:
    """Bounded diagnostic example; never contains raw CSV text."""

    row_number: int
    code: str


@dataclass(frozen=True, slots=True)
class CaptureQuality:
    """Ingestion facts. Counts cover records, not physical CSV lines.

    Telemetry and timestamp counts cover accepted frames. Empty defaults mean
    quality was not measured (e.g. a caller constructed CaptureData directly).
    """

    total_row_count: int = 0
    skipped_frame_counts: dict[str, int] = field(default_factory=dict)
    missing_telemetry_counts: dict[str, int] = field(default_factory=dict)
    timestamp_imputed_count: int = 0
    timestamp_regression_count: int = 0
    timestamp_duplicate_count: int = 0
    issues: tuple[QualityIssue, ...] = ()
    issues_omitted_count: int = 0
    identity_status: str = "unknown"
    mixed_swap_chain: bool = False


@dataclass(frozen=True, slots=True)
class CaptureData:
    """Normalized capture independent of its original CSV layout."""

    source_path: Path
    columns: DetectedColumns
    samples: tuple[FrameSample, ...]
    skipped_row_count: int = 0
    invalid_telemetry_counts: dict[str, int] = field(default_factory=dict)
    quality: CaptureQuality = field(default_factory=CaptureQuality)
