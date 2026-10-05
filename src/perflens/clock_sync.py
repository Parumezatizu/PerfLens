"""Explicit clock-domain mappings used by cross-source post-capture work."""

from __future__ import annotations

import ctypes
import math
import os
from dataclasses import dataclass


_FILETIME_UNIX_EPOCH_TICKS = 116_444_736_000_000_000
_MAX_ALIGNMENT_RESIDUAL_NS = 5_000_000
_MAX_SLOPE_DRIFT_PPM = 5_000


class ClockSyncError(ValueError):
    """Raised when a clock-domain mapping is missing or invalid."""


@dataclass(frozen=True, slots=True)
class ClockAnchor:
    """A measured point linking source ticks to a reference nanosecond clock."""

    source_ticks: int
    reference_ns: int
    uncertainty_ns: int = 0
    label: str = "sample"

    def __post_init__(self) -> None:
        for name, value in (("source_ticks", self.source_ticks), ("reference_ns", self.reference_ns)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name}は0以上の整数である必要があります")
        if isinstance(self.uncertainty_ns, bool) or not isinstance(self.uncertainty_ns, int) or self.uncertainty_ns < 0:
            raise ValueError("uncertainty_nsは0以上の整数である必要があります")
        if not isinstance(self.label, str) or not self.label.strip() or len(self.label) > 128:
            raise ValueError("labelは1..128文字の文字列である必要があります")


@dataclass(frozen=True, slots=True)
class ClockAlignment:
    """Validated affine mapping from a monotonic source clock to UTC nanoseconds."""

    source_domain: str
    target_domain: str
    frequency: int
    anchors: tuple[ClockAnchor, ...]
    slope_ns_per_tick: float | None
    offset_ns: float | None
    origin_ticks: int | None
    origin_reference_ns: int | None
    maximum_residual_ns: int | None
    valid: bool
    reason: str | None = None

    def map_ticks(self, ticks: int) -> int:
        if (
            not self.valid
            or self.slope_ns_per_tick is None
            or self.origin_ticks is None
            or self.origin_reference_ns is None
        ):
            raise ClockSyncError(self.reason or "clock alignment is unavailable")
        if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 0:
            raise ClockSyncError("source timestamp is invalid")
        mapped = self.origin_reference_ns + round((ticks - self.origin_ticks) * self.slope_ns_per_tick)
        if mapped < 0:
            raise ClockSyncError("mapped timestamp is outside the supported UTC range")
        return mapped

    def unmap_reference_ns(self, value_ns: int) -> int:
        if (
            not self.valid
            or self.slope_ns_per_tick is None
            or self.origin_ticks is None
            or self.origin_reference_ns is None
        ):
            raise ClockSyncError(self.reason or "clock alignment is unavailable")
        if isinstance(value_ns, bool) or not isinstance(value_ns, int) or value_ns < 0:
            raise ClockSyncError("reference timestamp is invalid")
        return self.origin_ticks + round((value_ns - self.origin_reference_ns) / self.slope_ns_per_tick)


def fit_qpc_utc_alignment(
    anchors: tuple[ClockAnchor, ...] | list[ClockAnchor],
    qpc_frequency: int,
    *,
    maximum_residual_ns: int = _MAX_ALIGNMENT_RESIDUAL_NS,
    maximum_slope_drift_ppm: int = _MAX_SLOPE_DRIFT_PPM,
) -> ClockAlignment:
    """Fit QPC ticks to UTC only when multiple valid measured anchors exist."""

    samples = tuple(anchors)
    invalid = lambda reason: ClockAlignment(
        "windows_qpc", "windows_utc", qpc_frequency if isinstance(qpc_frequency, int) else 0,
        samples, None, None, None, None, None, False, reason,
    )
    if isinstance(qpc_frequency, bool) or not isinstance(qpc_frequency, int) or qpc_frequency <= 0:
        return invalid("QPC frequency is unavailable or invalid")
    if len(samples) < 2 or not all(isinstance(item, ClockAnchor) for item in samples):
        return invalid("at least two QPC/UTC synchronization anchors are required")
    ordered = sorted(samples, key=lambda item: item.source_ticks)
    if len({item.source_ticks for item in ordered}) != len(ordered):
        return invalid("QPC synchronization anchors contain duplicate ticks")
    if any(right.reference_ns <= left.reference_ns for left, right in zip(ordered, ordered[1:])):
        return invalid("UTC synchronization anchors are not strictly increasing")

    first, last = ordered[0], ordered[-1]
    delta_ticks = last.source_ticks - first.source_ticks
    if delta_ticks <= 0:
        return invalid("QPC synchronization interval is empty")
    slope = (last.reference_ns - first.reference_ns) / delta_ticks
    expected_slope = 1_000_000_000 / qpc_frequency
    drift_ppm = abs(slope - expected_slope) / expected_slope * 1_000_000
    if not math.isfinite(slope) or drift_ppm > maximum_slope_drift_ppm:
        return invalid("measured QPC/UTC clock rate exceeds the allowed drift")
    residuals = [
        abs(
            first.reference_ns
            + round((anchor.source_ticks - first.source_ticks) * slope)
            - anchor.reference_ns
        )
        + anchor.uncertainty_ns
        for anchor in ordered
    ]
    worst_residual = max(residuals)
    if worst_residual > maximum_residual_ns:
        return invalid("QPC/UTC anchors do not fit a stable mapping")
    return ClockAlignment(
        "windows_qpc", "windows_utc", qpc_frequency, tuple(ordered), slope,
        first.reference_ns - first.source_ticks * slope, first.source_ticks,
        first.reference_ns, worst_residual, True, None,
    )


def parse_utc_timestamp_ns(value: str) -> int:
    """Parse an ISO-8601 ETW timestamp into UTC nanoseconds since Unix epoch."""

    if not isinstance(value, str) or not value.strip():
        raise ClockSyncError("ETW source timestamp is missing")
    from datetime import datetime, timezone

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ClockSyncError("ETW source timestamp is malformed") from exc
    if parsed.tzinfo is None:
        raise ClockSyncError("ETW source timestamp has no UTC offset")
    return round(parsed.astimezone(timezone.utc).timestamp() * 1_000_000_000)


def query_windows_qpc_anchor(label: str) -> tuple[ClockAnchor, int]:
    """Take a low-cost QPC/precise-UTC pair on Windows; never invent Linux QPC."""

    if os.name != "nt":
        raise ClockSyncError("Windows QPC is unavailable on this platform")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    frequency = ctypes.c_longlong()
    if not kernel32.QueryPerformanceFrequency(ctypes.byref(frequency)) or frequency.value <= 0:
        raise ClockSyncError("QueryPerformanceFrequency failed")
    before = ctypes.c_longlong()
    after = ctypes.c_longlong()
    if not kernel32.QueryPerformanceCounter(ctypes.byref(before)):
        raise ClockSyncError("QueryPerformanceCounter failed")

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    precise = _FileTime()
    try:
        get_precise = kernel32.GetSystemTimePreciseAsFileTime
    except AttributeError as exc:
        raise ClockSyncError("GetSystemTimePreciseAsFileTime is unavailable") from exc
    get_precise(ctypes.byref(precise))
    if not kernel32.QueryPerformanceCounter(ctypes.byref(after)):
        raise ClockSyncError("QueryPerformanceCounter failed")
    filetime_ticks = (int(precise.high) << 32) | int(precise.low)
    utc_ns = (filetime_ticks - _FILETIME_UNIX_EPOCH_TICKS) * 100
    uncertainty_ns = max(0, round((after.value - before.value) * 1_000_000_000 / frequency.value / 2))
    anchor = ClockAnchor((before.value + after.value) // 2, utc_ns, uncertainty_ns, label)
    return anchor, int(frequency.value)


__all__ = [
    "ClockAlignment",
    "ClockAnchor",
    "ClockSyncError",
    "fit_qpc_utc_alignment",
    "parse_utc_timestamp_ns",
    "query_windows_qpc_anchor",
]
