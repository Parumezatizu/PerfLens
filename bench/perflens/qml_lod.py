"""Level-of-detail decimation for the QML frame-time chart (pure functions).

A full capture can hold tens of thousands of points.  The chart never draws
more than a few thousand: samples are grouped into time buckets and each
bucket keeps its minimum and maximum, so stutter peaks can never disappear
no matter how far out the user zooms.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence


def decimate_min_max(
    times: Sequence[float],
    values: Sequence[float],
    max_points: int,
) -> tuple[list[float], list[float]]:
    """Downsample to at most max_points while preserving peaks.

    Returns (times, values) with an even count: each bucket contributes its
    minimum then its maximum (in time order).  Buckets with a single sample
    contribute it once.  Non-finite values are dropped before bucketing.
    """

    if isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < 2:
        raise ValueError("max_pointsは2以上の整数である必要があります")
    pairs = [
        (float(time), float(value))
        for time, value in zip(times, values)
        if isinstance(time, (int, float))
        and isinstance(value, (int, float))
        and math.isfinite(time)
        and math.isfinite(value)
    ]
    if len(pairs) <= max_points:
        return [time for time, _ in pairs], [value for _, value in pairs]
    bucket_count = max(1, max_points // 2)
    size = len(pairs) / bucket_count
    out_times: list[float] = []
    out_values: list[float] = []
    for index in range(bucket_count):
        chunk = pairs[math.floor(index * size) : math.floor((index + 1) * size)]
        if not chunk:
            continue
        if len(chunk) == 1:
            out_times.append(chunk[0][0])
            out_values.append(chunk[0][1])
            continue
        minimum = min(chunk, key=lambda item: item[1])
        maximum = max(chunk, key=lambda item: item[1])
        first, second = (
            (minimum, maximum) if minimum[0] <= maximum[0] else (maximum, minimum)
        )
        out_times.extend((first[0], second[0]))
        out_values.extend((first[1], second[1]))
    return out_times, out_values


def view_window(
    times: Sequence[float],
    *,
    center: float | None = None,
    span: float | None = None,
) -> tuple[float, float]:
    """Clamp a requested (center, span) time window to the data extent."""

    finite = [float(time) for time in times if isinstance(time, (int, float)) and math.isfinite(time)]
    if not finite:
        return (0.0, 1.0)
    start, end = min(finite), max(finite)
    if end <= start:
        return (start, start + 1.0)
    if center is None or span is None or not math.isfinite(span) or span <= 0:
        return (start, end)
    half = min(span, end - start) / 2.0
    middle = min(max(center, start + half), end - half)
    return (middle - half, middle + half)


def slice_window(
    times: Sequence[float],
    values: Sequence[float],
    start: float,
    end: float,
) -> tuple[list[float], list[float]]:
    """Return the samples inside [start, end] (inclusive, time-ordered input)."""

    return (
        [time for time, value in zip(times, values) if start <= time <= end],
        [value for time, value in zip(times, values) if start <= time <= end],
    )


def iter_bucket_spikes(
    times: Iterable[float],
    values: Iterable[float],
    *,
    threshold_ms: float,
) -> list[tuple[float, float]]:
    """Collect (time, value) spikes at or above the stutter threshold."""

    if isinstance(threshold_ms, bool) or not isinstance(threshold_ms, (int, float)):
        raise ValueError("threshold_msは数値である必要があります")
    limit = float(threshold_ms)
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("threshold_msは有限の正数である必要があります")
    return [
        (float(time), float(value))
        for time, value in zip(times, values)
        if isinstance(time, (int, float))
        and isinstance(value, (int, float))
        and math.isfinite(time)
        and math.isfinite(value)
        and value >= limit
    ]


__all__ = [
    "decimate_min_max",
    "iter_bucket_spikes",
    "slice_window",
    "view_window",
]
